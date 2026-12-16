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
	monkeypatch.setattr(gitpush, "_roots", lambda: [tmp_path])
	confirm = Yes(answer)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work folder")
	assert result["ok"] is answer and confirm.asked[0][0] == "git_push" and "note.txt" in confirm.asked[0][2]["Files"]
	pushed = subprocess.run(["git", "-C", str(tmp_path / "remote.git"), "log", "--oneline"], capture_output=True, text=True).stdout
	assert bool(pushed.strip()) is answer


@needs_git
async def test_a_secret_stops_it_before_asking(tmp_path, monkeypatch):
	subprocess.run(["git", "init", "-b", "main", "work"], cwd=tmp_path, check=True, capture_output=True)
	subprocess.run(["git", "remote", "add", "origin", "x"], cwd=tmp_path / "work", check=True, capture_output=True)
	(tmp_path / "work" / ".env").write_text("A=1")
	monkeypatch.setattr(gitpush, "_roots", lambda: [tmp_path])
	confirm = Yes(True)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work")
	assert not result["ok"] and ".env" in result["say"] and not confirm.asked


@pytest.mark.parametrize("said, names, meant", [("Ronak", ["Raunak", "Mom", "Biao"], "Raunak"), ("rownak", ["Raunak Sharma"], "Raunak Sharma"), ("Ronak", ["Mom", "Dad"], ""), ("Ram", ["Ram A", "Ram B"], "")])
def test_a_name_heard_a_little_differently(said, names, meant):
	from yuna_agent.messages import closest

	assert closest(said, names) == meant


@needs_git
@pytest.mark.parametrize("trouble", ["an old commit", "a token", "a filter", "two places"])
async def test_what_stops_a_push(tmp_path, monkeypatch, trouble):
	work = tmp_path / "work"
	run = lambda *args: subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, text=True).stdout
	work.mkdir()
	for args in (("init", "-b", "main"), ("config", "user.email", "a@example.com"), ("config", "user.name", "A"), ("remote", "add", "origin", "https://example.com/a.git")):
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
	else:
		(work / "a.txt").write_text("a")
		run("remote", "set-url", "--add", "--push", "origin", "https://example.com/a.git")
		run("remote", "set-url", "--add", "--push", "origin", "https://example.org/b.git")
	monkeypatch.setattr(gitpush, "_roots", lambda: [tmp_path])
	confirm = Yes(True)
	result = await PushSkill(type("A", (), {"confirmations": confirm})()).push_project("work")
	assert not result["ok"] and not confirm.asked
