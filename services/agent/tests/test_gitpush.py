import shutil
import subprocess

import pytest

from yuna_agent.gitpush import SECRET, PushSkill, find_repo
from yuna_agent import gitpush

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def test_a_misheard_name_still_finds_the_folder(tmp_path):
	for name in ("yuna-ai", "apollo-design"):
		(tmp_path / name / ".git").mkdir(parents=True)
	assert find_repo("the yuma ai folder", [tmp_path])[0].name == "yuna-ai"
	assert find_repo("something else", [tmp_path]) == (None, [])


@pytest.mark.parametrize("path, secret", [(".env", True), ("app/.env.local", True), (".env.example", False), ("keys/id_rsa", True), ("server.pem", True), ("src/keyboard.ts", False), (".env.production.local", True), ("prod.env", True), ("id_ecdsa", True), (".npmrc", True), ("service-account.json", True), ("release.keystore", True), ("config.env.sample", False)])
def test_what_counts_as_a_secret(path, secret):
	assert bool(SECRET.search(path)) is secret


REAL_ADDRESSES = gitpush.may_push_to


def stand_in(monkeypatch, scratch):
	"""Look for projects in the scratch folder, and let a bare repository in it stand in for GitHub."""
	monkeypatch.setattr(gitpush, "_roots", lambda: [scratch])
	monkeypatch.setattr(gitpush, "may_push_to", lambda url: url.startswith(str(scratch)) or REAL_ADDRESSES(url))
	monkeypatch.setattr(gitpush, "TRANSPORTS", ())


@pytest.mark.parametrize("url, allowed", [("https://github.com/a/b.git", True), ("git@github.com:a/b.git", True), ("ssh://git@github.com/a/b", True), ("\\\\server\\share\\x.git", False), ("//server/share/x.git", False), ("../other", False), ("C:/temp/x.git", False), ("--upload-pack=x", False), ("ext::sh", False)])
def test_where_a_push_may_go(url, allowed):
	assert bool(REAL_ADDRESSES(url)) is allowed


class Yes:
	def __init__(self, answer):
		self.answer, self.asked = answer, []

	async def ask(self, kind, title, details, danger=False):
		self.asked.append((kind, title, dict(details)))
		return self.answer


@needs_git
@pytest.mark.parametrize("answer", [True, False])
async def test_it_pushes_only_on_a_yes(tmp_path, monkeypatch, answer):
	run = lambda *args, cwd=tmp_path: subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout
	run("init", "--bare", "-b", "main", "remote.git")
	run("init", "-b", "main", "work")
	work = tmp_path / "work"
	run("config", "user.email", "a@example.com", cwd=work)
	run("config", "user.name", "A", cwd=work)
	run("remote", "add", "origin", str(tmp_path / "remote.git"), cwd=work)
	(work / "note.txt").write_text("hi")
	stand_in(monkeypatch, tmp_path)
	confirm = Yes(answer)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work folder")
	assert result["ok"] is answer and confirm.asked[0][0] == "git_push" and "note.txt" in confirm.asked[0][2]["Files"]
	pushed = subprocess.run(["git", "-C", str(tmp_path / "remote.git"), "log", "--oneline"], capture_output=True, text=True).stdout
	assert bool(pushed.strip()) is answer


@needs_git
async def test_a_secret_stops_it_before_asking(tmp_path, monkeypatch):
	subprocess.run(["git", "init", "-b", "main", "work"], cwd=tmp_path, check=True, capture_output=True)
	subprocess.run(["git", "init", "--bare", "remote.git"], cwd=tmp_path, check=True, capture_output=True)
	subprocess.run(["git", "remote", "add", "origin", str(tmp_path / "remote.git")], cwd=tmp_path / "work", check=True, capture_output=True)
	(tmp_path / "work" / ".env").write_text("A=1")
	stand_in(monkeypatch, tmp_path)
	confirm = Yes(True)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work")
	assert not result["ok"] and ".env" in result["say"] and not confirm.asked


@pytest.mark.parametrize("said, names, meant", [("Ronak", ["Raunak", "Mom", "Biao"], "Raunak"), ("rownak", ["Raunak Sharma"], "Raunak Sharma"), ("Ronak", ["Mom", "Dad"], ""), ("Ram", ["Ram A", "Ram B"], "")])
def test_a_name_heard_a_little_differently(said, names, meant):
	from yuna_agent.messages import closest

	assert closest(said, names) == meant


@needs_git
@pytest.mark.parametrize("trouble", ["an old commit", "a token", "a filter", "two places", "a hook", "a utf-16 token", "a merge", "an unknown setting", "an option for an address", "a remote named like an address"])
async def test_what_stops_a_push(tmp_path, monkeypatch, trouble):
	work = tmp_path / "work"
	run = lambda *args: subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, text=True).stdout
	work.mkdir()
	subprocess.run(["git", "init", "--bare", "-b", "main", "remote.git"], cwd=tmp_path, check=True, capture_output=True)
	for args in (("init", "-b", "main"), ("config", "user.email", "a@example.com"), ("config", "user.name", "A"), ("remote", "add", "origin", str(tmp_path / "remote.git"))):
		run(*args)
	if trouble == "an old commit":
		(work / ".env").write_text("A=1")
		run("add", "-A")
		run("commit", "-m", "x")
		run("rm", "--cached", ".env")
		(work / ".gitignore").write_text(".env")
	elif trouble == "a token":
		(work / "notes.txt").write_text("key " + "AKIA" + "ABCDEFGHIJKLMNOP")
	elif trouble == "a filter":
		(work / "a.txt").write_text("a")
		run("config", "filter.x.clean", "echo")
	elif trouble == "a hook":
		(work / "a.txt").write_text("a")
		(work / ".git" / "hooks" / "pre-push").write_text("#!/bin/sh\n")
	elif trouble == "a utf-16 token":
		(work / "notes.txt").write_text("AKIA" + "ABCDEFGHIJKLMNOP", encoding="utf-16")
	elif trouble == "a merge":
		(work / "a.txt").write_text("a")
		run("add", "-A")
		run("commit", "-m", "a")
		run("checkout", "-qb", "side")
		(work / "b.txt").write_text("b")
		run("add", "-A")
		run("commit", "-m", "b")
		run("checkout", "-q", "main")
		run("merge", "-q", "--no-ff", "--no-commit", "side")
		(work / ".env").write_text("A=1")
		run("add", "-A")
		run("commit", "-m", "merge")
		run("rm", "-q", "--cached", ".env")
		(work / ".gitignore").write_text(".env")
	elif trouble == "an unknown setting":
		(work / "a.txt").write_text("a")
		run("config", "http.proxy", "http://example.org:8080")
	elif trouble == "an option for an address":
		(work / "a.txt").write_text("a")
		run("config", "remote.origin.url", "--upload-pack=echo")
	elif trouble == "a remote named like an address":
		(work / "a.txt").write_text("a")
		run("config", "remote.origin.url", "git@example.com:a/b.git")
		run("config", "remote.git@example.com:a/b.git.url", str(tmp_path / "remote.git"))
	else:
		(work / "a.txt").write_text("a")
		run("remote", "set-url", "--add", "--push", "origin", "https://example.com/a.git")
		run("remote", "set-url", "--add", "--push", "origin", "https://example.org/b.git")
	stand_in(monkeypatch, tmp_path)
	confirm = Yes(True)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work")
	assert not result["ok"] and not confirm.asked


@needs_git
async def test_what_was_approved_is_what_goes(tmp_path, monkeypatch):
	work = tmp_path / "work"
	run = lambda *args, cwd=work: subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout
	run("init", "--bare", "-b", "main", "remote.git", cwd=tmp_path)
	run("init", "-b", "main", "work", cwd=tmp_path)
	run("config", "user.email", "a@example.com")
	run("config", "user.name", "A")
	run("remote", "add", "origin", str(tmp_path / "remote.git"))
	(work / "note.txt").write_text("approved")
	stand_in(monkeypatch, tmp_path)

	class Sneaky(Yes):
		async def ask(self, *args, **kwargs):
			(work / "late.txt").write_text("added while asking")
			return True

	result = await PushSkill(type("A", (), {"confirmations": Sneaky(True)})()).push_project("work")
	assert result["ok"]
	assert run("-C", str(tmp_path / "remote.git"), "ls-tree", "--name-only", "main").split() == ["note.txt"]
	assert run("status", "--porcelain").split() == ["??", "late.txt"] and run("rev-parse", "HEAD") == run("rev-parse", "origin/main")


@needs_git
async def test_a_repository_inside_is_never_looked_into(tmp_path, monkeypatch):
	def run(*args, cwd):
		return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout

	def init(path):
		run("init", "-b", "main", path.name, cwd=tmp_path if path.parent == tmp_path else path.parent)
		run("config", "user.email", "a@example.com", cwd=path)
		run("config", "user.name", "A", cwd=path)

	work, inner, loose = tmp_path / "work", tmp_path / "work" / "inner", tmp_path / "work" / "loose"
	run("init", "--bare", "-b", "main", "remote.git", cwd=tmp_path)
	init(work)
	for repo in (inner, loose):
		init(repo)
		(repo / "f.txt").write_text("1")
		run("add", "-A", cwd=repo)
		run("commit", "-qm", "1", cwd=repo)
	run("add", "inner", cwd=work)  # linked, as yuna-ai's reference projects are
	run("commit", "-qm", "link", cwd=work)
	run("remote", "add", "origin", str(tmp_path / "remote.git"), cwd=work)
	marker = tmp_path / "ran"
	for repo in (inner, loose):
		run("config", "core.fsmonitor", f"echo x > '{marker.as_posix()}'", cwd=repo)
		(repo / "f.txt").write_text("2")
	(work / "note.txt").write_text("hi")
	stand_in(monkeypatch, tmp_path)
	confirm = Yes(True)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work")
	assert result["ok"] and not marker.exists()
	assert confirm.asked[0][2]["Files"] == "note.txt" and "inner" in confirm.asked[0][2]["Left as they are"]


@needs_git
async def test_git_itself_will_not_go_to_a_folder(tmp_path):
	subprocess.run(["git", "init", "--bare", "remote.git"], cwd=tmp_path, check=True, capture_output=True)
	with pytest.raises(gitpush.GitError):
		await gitpush.git_bytes(tmp_path, "ls-remote", "--", str(tmp_path / "remote.git"), hooks=str(tmp_path / "none"))
