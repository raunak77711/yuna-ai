"""Pushing one of the owner's project folders to GitHub, by name.

No terminal is opened and nothing is typed anywhere: git is run directly, on a folder found on the Desktop or in
Documents. What would be committed and where it would go is shown for a yes first, and files that look like secrets are
never committed.
"""

from __future__ import annotations

import asyncio
import difflib
import os
import re
import shutil
from pathlib import Path

# File names that hold secrets; example and template files are meant to be shared.
SECRET = re.compile(
	r"(^|/)(?![^/]*\.(example|sample|template)$)("
	r"[^/]*\.env(\.[\w-]+)*|id_(rsa|dsa|ecdsa|ed25519)|\.npmrc|\.pypirc|\.netrc|\.git-credentials"
	r"|(credentials|secrets?|client_secret|service[-_]?account)[\w.-]*\.(json|ya?ml|toml)|[^/]*\.(pem|key|pfx|p12|ppk|jks|keystore))$",
	re.I,
)
# Keys and tokens written inside a file, whatever it is called.
TOKEN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}\b|\bgh[pousr]_[0-9A-Za-z]{36,}|\bgithub_pat_[0-9A-Za-z_]{40,}|\bsk-(ant-|proj-)?[A-Za-z0-9_-]{32,}|\bxox[abprs]-[0-9A-Za-z-]{20,}")
# Repository settings that make git run a program or send things somewhere else: a folder carrying one isn't pushed for you.
RUNS_THINGS = re.compile(r"^(filter\.|alias\.|protocol\.|gpg\.|include|url\.|core\.(hookspath|sshcommand|fsmonitor|pager|editor|askpass|gitproxy)|credential\..*helper|diff\..*\.(textconv|command)|merge\..*\.driver|remote\..*\.(receivepack|uploadpack|vcs)|commit\.gpgsign|push\.gpgsign)", re.I)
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


async def git(folder: Path, *args: str, timeout: float = 30) -> str:
	exe = shutil.which("git")
	if exe is None:
		raise GitError("Git isn't installed on this PC.")
	process = await asyncio.create_subprocess_exec(
		exe, "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-c", "protocol.ext.allow=never", "-C", str(folder), *args,
		stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
		env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},  # never wait on a password prompt nobody can see
	)
	try:
		out, err = await asyncio.wait_for(process.communicate(), timeout)
	except TimeoutError:
		process.kill()
		raise GitError("Git took too long, so I stopped it.") from None
	if process.returncode:
		lines = [line for line in err.decode(errors="replace").splitlines() if line.startswith(("error:", "fatal:", " ! ", "hint:"))]
		raise GitError(CREDENTIALS.sub("", lines[0] if lines else "Git said no."))
	return out.decode(errors="replace")


async def changed_files(folder: Path) -> list[str]:
	"""What `git add -A` would pick up: paths from the repository's top, ignored files left out."""
	entries = (await git(folder, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")).split("\0")
	return [entry[3:] for entry in entries if len(entry) > 3]


def unsafe_setting(config: str) -> str:
	"""The first setting in `git config --list -z` output that makes git run something, or ''."""
	return next((key for entry in config.split("\0") if (key := entry.partition("\n")[0]) and RUNS_THINGS.search(key)), "")


async def outgoing(folder: Path, remote: str) -> tuple[list[str], str]:
	"""The files and added lines of every commit the push would send: those no branch on that remote has yet."""
	try:
		await git(folder, "rev-parse", "--verify", "HEAD")
	except GitError:
		return [], ""  # no commit yet
	span = ("HEAD", "--not", f"--remotes={remote}")
	names = await git(folder, "log", "-z", "--name-only", "--no-renames", "--format=", *span, timeout=60)
	patch = await git(folder, "log", "-p", "--no-ext-diff", "--no-textconv", "--format=", *span, timeout=60)
	return [n.strip("\n") for n in names.split("\0") if n.strip("\n")], "\n".join(line for line in patch.splitlines() if line.startswith("+"))


def holds_token(folder: Path, files: list[str]) -> str:
	"""The first changed file with a key or token written in it, or ''."""
	for name in files:
		path = folder / name
		try:
			if path.is_file() and path.stat().st_size <= 2_000_000 and TOKEN.search(path.read_text(errors="ignore")):
				return name
		except OSError:
			pass
	return ""


async def destinations(folder: Path, remote: str) -> list[str]:
	return (await git(folder, "remote", "get-url", "--push", "--all", remote)).split()


class PushSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant

	async def push_project(self, folder: str) -> dict:
		repo, several = find_repo(folder)
		if repo is None:
			if several:
				return {"ok": False, "private": True, "say": f"More than one folder sounds like that: {', '.join(several)}. Which one?"}
			return {"ok": False, "say": f"I don't see a git project called {folder} on your Desktop or in Documents."}
		name = repo.name
		try:
			# Read before anything else: `status` alone can run a program a repository's settings name.
			setting = unsafe_setting(await git(repo, "config", "--local", "--includes", "--list", "-z"))
			if setting:
				return {"ok": False, "private": True, "say": f"I didn't push {name}: its Git settings include {setting}, which can run a program. Push it yourself after checking it."}
			files = await changed_files(repo)
			try:
				branch = (await git(repo, "symbolic-ref", "--short", "HEAD")).strip()  # works before the first commit too
			except GitError:
				branch = ""
			if not branch:
				return {"ok": False, "say": f"{name} isn't on a branch, so I didn't push it."}
			remotes = (await git(repo, "remote")).split()
			if not remotes:
				return {"ok": False, "say": f"{name} has nowhere to push to yet. Add a GitHub remote first."}
			remote = "origin" if "origin" in remotes else remotes[0]
			urls = await destinations(repo, remote)
			if len(urls) != 1:
				return {"ok": False, "private": True, "say": f"{name} pushes to {len(urls)} places at once, so push it yourself."}
			url = CREDENTIALS.sub("", urls[0])
			try:
				ahead = int((await git(repo, "rev-list", "--count", "@{upstream}..HEAD")).strip())
				tracked = True
			except GitError:
				ahead, tracked = 0, False
			if not files and tracked and not ahead:
				return {"ok": True, "private": True, "say": f"{name} has nothing new to push."}
			old_files, old_lines = await outgoing(repo, remote)
			secret = [f for f in dict.fromkeys([*files, *old_files]) if SECRET.search(f)]
			token = holds_token(repo, files) or ("a commit waiting to go" if TOKEN.search(old_lines) else "")
			if token:
				return {"ok": False, "private": True, "say": f"I didn't push {name}: there's a key or token in {token}. Take it out first."}
			if secret:
				return {"ok": False, "private": True, "say": f"I didn't push {name}: {', '.join(secret[:3])} looks like it holds secrets. Take it out of Git first."}
			ahead = ahead if tracked else len((await git(repo, "log", "--format=%h", "HEAD", "--not", f"--remotes={remote}")).split()) if old_files else 0
			hooks = repo / ".git" / "hooks"
			active = [h.name for h in hooks.iterdir() if h.is_file() and h.suffix != ".sample"] if hooks.is_dir() else []
			shown = ", ".join(files[:10]) + (f" and {len(files) - 10} more" if len(files) > 10 else "")
			what = f"Commit {len(files)} changed file{'s' if len(files) != 1 else ''} and push" if files else "Push"
			details = [("Folder", str(repo)), ("Branch", branch), ("To", url), *([("Files", shown)] if files else []), *([("Commits waiting", str(ahead))] if ahead else []), *([("Scripts Git will run", ", ".join(active))] if active else [])]
			if self.a.confirmations is None or not await self.a.confirmations.ask("git_push", f"{what} {name} to GitHub?", details, danger=True):
				return {"ok": False, "say": "Okay, I didn't push anything.", "refused": True}
			if await destinations(repo, remote) != urls:
				return {"ok": False, "say": f"Where {name} pushes to changed while I was asking, so I stopped."}
			if files:
				if await changed_files(repo) != files or holds_token(repo, files):
					return {"ok": False, "say": f"The files in {name} changed while I was asking, so I stopped. Ask me again."}
				await git(repo, "add", "-A", timeout=120)
				await git(repo, "commit", "-m", f"Update {len(files)} file{'s' if len(files) != 1 else ''} (pushed by Yuna)", timeout=120)
			await git(repo, "push", *([] if tracked else ["-u"]), remote, branch, timeout=180)
		except GitError as error:
			return {"ok": False, "private": True, "say": f"I couldn't push {name}. {error}"}
		return {"ok": True, "private": True, "say": f"Pushed {name} to GitHub, on {branch}."}


ROUTES = [
	(re.compile(r"^(?:git )?(?:commit and )?push (?:the |my )?(?P<f>[\w .-]{2,40}?) (?:folder|project|repo)(?: (?:to|on) (?:git|github))?(?: for me)?$"), lambda m: ("push_project", {"folder": m.group("f")})),
	(re.compile(r"^(?:git )?(?:commit and )?push (?:the |my )?(?P<f>[\w .-]{2,40}?) (?:to|on) (?:git|github)(?: for me)?$"), lambda m: ("push_project", {"folder": m.group("f")})),
]
