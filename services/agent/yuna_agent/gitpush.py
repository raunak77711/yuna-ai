"""Pushing one of the owner's project folders to GitHub, by name.

No terminal is opened and nothing is typed anywhere: git is run directly, on a folder found on the Desktop or in
Documents. The new commit is built first, without touching the branch; that exact commit is checked for secrets, shown
for a yes, and is the only thing pushed. Project hooks never run, and a repository that could run programs of its own
(hooks, filters, submodules) is left for the owner to push.
"""

from __future__ import annotations

import asyncio
import difflib
import os
import re
import shutil
import tempfile
from pathlib import Path

# File names that hold secrets; example and template files are meant to be shared.
SECRET = re.compile(
	r"(^|/)(?![^/]*\.(example|sample|template)$)("
	r"[^/]*\.env(\.[\w-]+)*|id_(rsa|dsa|ecdsa|ed25519)|\.npmrc|\.pypirc|\.netrc|\.git-credentials"
	r"|(credentials|secrets?|client_secret|service[-_]?account)[\w.-]*\.(json|ya?ml|toml)|[^/]*\.(pem|key|pfx|p12|ppk|jks|keystore))$",
	re.I,
)
# Keys and tokens written inside a file, whatever it is called.
TOKEN = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}\b|\bgh[pousr]_[0-9A-Za-z]{36,}|\bgithub_pat_[0-9A-Za-z_]{40,}|\bsk-(ant-|proj-)?[A-Za-z0-9_-]{32,}|\bxox[abprs]-[0-9A-Za-z-]{20,}")
# The only settings a repository may carry of its own and still be pushed from here. Anything else might make git run a
# program, or send the push or the password somewhere else, so it is left to the owner.
PLAIN_SETTING = re.compile(
	r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|precomposeunicode|autocrlf|eol|safecrlf|longpaths|protecthfs|protectntfs)"
	r"|user\..+|branch\..+|remote\.[\w-][\w.-]*\.(url|pushurl|fetch|gh-resolved|tagopt|prune)|push\.default|pull\.(rebase|ff)|init\.defaultbranch|gui\..+|merge\.conflictstyle)$",
	re.I,
)
# Where a push may go: the usual web and SSH addresses (never one that git could read as an option or a helper program).
ADDRESS = re.compile(r"^(https://[^-\s]\S*|ssh://[^-\s]\S*|[\w.-]+@[\w.-]+:(?!:)[^-\s]\S*)$")
# Git itself may only connect over the web or SSH: not to a folder, a network share or a helper program.
TRANSPORTS = ("-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "-c", "protocol.ssh.allow=always")
CHECK_LIMIT = 200_000_000  # bytes of new content; more than this can't be checked here, so it isn't pushed
CREDENTIALS = re.compile(r"(?<=://)[^/@]+@")
FILLER = {"the", "my", "a", "folder", "project", "repo", "repository", "code", "on", "in", "desktop", "documents", "of"}


class GitError(Exception):
	pass


def _key(name: str) -> str:
	return "".join(w for w in re.findall(r"[^\W_]+", name.lower()) if w not in FILLER)


def _roots() -> list[Path]:
	home = Path(os.environ.get("USERPROFILE") or Path.home())
	return [p for p in (home / "Desktop", home / "OneDrive" / "Desktop", home / "Documents", home / "OneDrive" / "Documents") if p.is_dir()]


def find_repo(said: str, roots: list[Path] | None = None) -> tuple[Path | None, list[str]]:
	"""The git folder meant, forgiving how a name was heard ("yuma ai" for yuna-ai). Two close ones: neither."""
	wanted = _key(said)
	if not wanted:
		return None, []
	repos: list[Path] = []
	for root in _roots() if roots is None else roots:
		for folder in root.iterdir():
			if (folder / ".git").exists():
				repos.append(folder)
			elif folder.is_dir():
				try:
					repos += [inner for inner in folder.iterdir() if (inner / ".git").exists()]
				except OSError:
					pass
	scored = sorted(((difflib.SequenceMatcher(None, wanted, _key(r.name)).ratio(), r) for r in repos), key=lambda s: -s[0])
	if not scored or scored[0][0] < 0.75:
		return None, []
	close = [r for score, r in scored if scored[0][0] - score < 0.05]
	return (close[0], []) if len(close) == 1 else (None, [str(r) for r in close[:3]])


async def git_bytes(folder: Path, *args: str, hooks: str, index: str = "", stdin: bytes | None = None, timeout: float = 60) -> bytes:
	exe = shutil.which("git")
	if exe is None:
		raise GitError("Git isn't installed on this PC.")
	env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1"}  # never wait on a prompt nobody can see
	if index:
		env["GIT_INDEX_FILE"] = index
	process = await asyncio.create_subprocess_exec(
		# `hooks` is an empty folder: no hook of any kind runs.
		exe, "-c", f"core.hooksPath={hooks}", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", *TRANSPORTS, "-c", "protocol.ext.allow=never", "-C", str(folder), *args,
		stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
	)
	try:
		out, err = await asyncio.wait_for(process.communicate(stdin), timeout)
	except TimeoutError:
		process.kill()
		raise GitError("Git took too long, so I stopped it.") from None
	if process.returncode:
		lines = [line for line in err.decode(errors="replace").splitlines() if line.startswith(("error:", "fatal:", " ! ", "hint:"))]
		raise GitError(CREDENTIALS.sub("", lines[0] if lines else "Git said no."))
	return out


async def why_not(run, repo: Path) -> str:
	"""Why this repository is left for the owner to push, or ''. Asked before anything that could run its programs."""
	entries = (await run("config", "--list", "--show-scope", "--includes", "-z")).split("\0")
	for scope, entry in zip(entries[::2], entries[1::2], strict=False):
		key = entry.partition("\n")[0]
		if scope in ("local", "worktree") and not PLAIN_SETTING.search(key):
			return f"its Git settings include {key}, which I don't know to be harmless"
	hooks = repo / ".git" / "hooks"
	if hooks.is_dir() and any(h.is_file() and h.suffix != ".sample" for h in hooks.iterdir()):
		return "it has its own Git hooks"
	return ""


def may_push_to(url: str) -> bool:
	return bool(ADDRESS.match(url))  # no folders, local or network: a folder used as a remote runs its own hooks


async def inner_repositories(run_bytes, index: str) -> list[str]:
	"""Repositories inside this one (linked or just lying there). Git is told to leave them alone and never looks inside:
	their own settings could run programs. Names are read exactly: one that can't be is one that can't be excluded."""
	async def listed(*args: str) -> list[str]:
		return (await run_bytes("ls-files", "-z", *args, index=index)).decode("utf-8").split("\0")

	linked = [entry.partition("\t")[2] for entry in await listed("-s") if entry.startswith("160000")]
	loose = [name.rstrip("/") for name in await listed("--others", "--exclude-standard") if name.endswith("/")]
	return linked + loose


async def unsafe_content(run, run_bytes, span: list[str]) -> str:
	"""What in the commits about to be sent must not be: a secret's file name, or a key written inside any file."""
	names = [n.strip("\n") for n in (await run("log", "-m", "-z", "--name-only", "--no-renames", "--format=", *span)).split("\0")]
	if secret := [n for n in dict.fromkeys(names) if n and SECRET.search(n)]:
		return f"{', '.join(secret[:3])} looks like it holds secrets"
	objects = dict(line.partition(" ")[::2] for line in (await run("rev-list", "--objects", *span)).splitlines())
	if not objects:
		return ""
	wanted = "".join(f"{sha}\n" for sha in objects).encode()
	sizes = {sha: int(size) for sha, kind, size in (line.split() for line in (await run_bytes("cat-file", "--batch-check", stdin=wanted)).decode().splitlines()) if kind == "blob"}
	if sum(sizes.values()) > CHECK_LIMIT:
		return "there's too much new content for me to check for secrets"
	data = await run_bytes("cat-file", "--batch", stdin="".join(f"{sha}\n" for sha in sizes).encode(), timeout=180)
	at = 0
	for sha, size in sizes.items():
		at = data.index(b"\n", at) + 1
		blob, at = data[at:at + size], at + size + 1
		if TOKEN.search(blob) or b"\0" in blob and TOKEN.search(blob.replace(b"\0", b"")):  # the second: UTF-16 text
			return f"there's a key or token in {objects[sha] or 'a file'}"
	return ""


class PushSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	async def push_project(self, folder: str) -> dict:
		repo, several = find_repo(folder)
		if repo is None:
			if several:
				return {"ok": False, "private": True, "say": f"More than one folder sounds like that: {', '.join(several)}. Which one?"}
			return {"ok": False, "say": f"I don't see a git project called {folder} on your Desktop or in Documents."}
		try:
			with tempfile.TemporaryDirectory(prefix="yuna-push-", ignore_cleanup_errors=True) as scratch:
				return await self._push(repo, scratch)
		except GitError as error:
			return {"ok": False, "private": True, "say": f"I couldn't push {repo.name}. {error}"}

	async def _push(self, repo: Path, scratch: str) -> dict:
		name = repo.name
		hooks, index = os.path.join(scratch, "no-hooks"), os.path.join(scratch, "index")
		os.mkdir(hooks)

		async def run_bytes(*args: str, **kwargs) -> bytes:
			return await git_bytes(repo, *args, hooks=hooks, **kwargs)

		async def run(*args: str, **kwargs) -> str:
			return (await run_bytes(*args, **kwargs)).decode(errors="replace")

		def left_to_you(why: str) -> dict:
			return {"ok": False, "private": True, "say": f"I didn't push {name}: {why}."}

		if why := await why_not(run, repo):
			return left_to_you(f"{why}. Push it yourself")
		try:
			branch = (await run("symbolic-ref", "--short", "HEAD")).strip()  # works before the first commit too
		except GitError:
			return left_to_you("it isn't on a branch")
		remotes = (await run("remote")).split()
		if not remotes:
			return {"ok": False, "say": f"{name} has nowhere to push to yet. Add a GitHub remote first."}
		remote = "origin" if "origin" in remotes else remotes[0]
		urls = (await run("remote", "get-url", "--push", "--all", remote)).split()
		if len(urls) != 1:
			return left_to_you(f"it pushes to {len(urls)} places at once. Push it yourself")
		if remote.startswith("-") or not may_push_to(urls[0]):
			return left_to_you("its push address isn't an ordinary web or SSH address. Push it yourself")
		try:
			head = (await run("rev-parse", "--verify", "HEAD")).strip()
		except GitError:
			head = ""  # no commit yet

		# The new commit is built on a private copy of the index: the branch and the owner's staging stay as they are.
		if head:
			await run("read-tree", head, index=index)
		try:
			inner = await inner_repositories(run_bytes, index)
		except UnicodeDecodeError:
			return left_to_you("some file names in it can't be read reliably. Push it yourself")
		await run("add", "-A", "--", ".", *(f":(exclude,literal){path}" for path in inner), index=index, timeout=180)
		tree = (await run("write-tree", index=index)).strip()
		changed = []
		if not head or tree != (await run("rev-parse", f"{head}^{{tree}}")).strip():
			changed = [f for f in (await run("ls-files", "-z", index=index) if not head else await run("diff-tree", "-r", "-z", "--name-only", "--no-renames", head, tree)).split("\0") if f]
		commit = head
		if changed:
			message = f"Update {len(changed)} file{'s' if len(changed) != 1 else ''} (pushed by Yuna)"
			commit = (await run("commit-tree", tree, *(["-p", head] if head else []), "-m", message)).strip()
		if not commit:
			return {"ok": True, "private": True, "say": f"{name} has nothing new to push."}

		# What the other end really has, asked there, not from this copy's memory of it.
		there = dict(line.split("\t")[::-1] for line in (await run("ls-remote", "--heads", "--", urls[0], timeout=60)).splitlines())
		known = []
		for sha in set(there.values()):
			try:
				await run("cat-file", "-e", f"{sha}^{{commit}}")
				known.append(sha)
			except GitError:
				pass
		span = [commit, "--not", *known]
		waiting = (await run("rev-list", "--count", *span)).strip()
		if waiting == "0" and there.get(f"refs/heads/{branch}") == commit:
			return {"ok": True, "private": True, "say": f"{name} has nothing new to push."}
		if why := await unsafe_content(run, run_bytes, span):
			return left_to_you(f"{why}. Take it out of Git first")

		shown = ", ".join(changed[:10]) + (f" and {len(changed) - 10} more" if len(changed) > 10 else "")
		what = f"Commit {len(changed)} changed file{'s' if len(changed) != 1 else ''} and push" if changed else "Push"
		details = [("Folder", str(repo)), ("Branch", branch), ("To", CREDENTIALS.sub("", urls[0])), *([("Files", shown)] if changed else []), ("Commits to send", waiting), *([("Left as they are", ", ".join(inner))] if inner else [])]
		if self.a.confirmations is None or not await self.a.confirmations.ask("git_push", f"{what} {name} to GitHub?", details, danger=True):
			return {"ok": False, "say": "Okay, I didn't push anything.", "refused": True}
		if why := await why_not(run, repo):
			return left_to_you(f"it changed while I was asking: {why}")
		# Exactly the commit that was checked and approved, to exactly the address that was shown.
		await run("push", "--no-recurse-submodules", "--", urls[0], f"{commit}:refs/heads/{branch}", timeout=180)
		if changed:
			try:  # only if the branch is still where it was; then bring the staging area up to it, files untouched
				await run("update-ref", f"refs/heads/{branch}", commit, head or "0" * 40)
				await run("reset", "-q", "--no-refresh")
			except GitError:
				return {"ok": True, "private": True, "say": f"Pushed {name}, but the folder changed meanwhile, so pull it before working on."}
		try:
			await run("update-ref", f"refs/remotes/{remote}/{branch}", commit)
			await run("branch", f"--set-upstream-to={remote}/{branch}", branch)
		except GitError:
			pass  # only this copy's note of where the server is
		return {"ok": True, "private": True, "say": f"Pushed {name} to GitHub, on {branch}."}


ROUTES = [
	(re.compile(r"^(?:git )?(?:commit and )?push (?:the |my )?(?P<f>[\w .-]{2,40}?) (?:folder|project|repo)(?: (?:to|on) (?:git|github))?(?: for me)?$"), lambda m: ("push_project", {"folder": m.group("f")})),
	(re.compile(r"^(?:git )?(?:commit and )?push (?:the |my )?(?P<f>[\w .-]{2,40}?) (?:to|on) (?:git|github)(?: for me)?$"), lambda m: ("push_project", {"folder": m.group("f")})),
]
