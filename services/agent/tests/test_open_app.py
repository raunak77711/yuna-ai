"""'Open Spotify': which installed app is meant, apps that must never be opened by a spoken name, and what she says about
the result. The app list is injected, so no Windows is involved."""

import time

import pytest

from test_windows import rig  # noqa: F401 - a fixture
from yuna_agent.desktop import DesktopError

APPS = [
	{"app_id": "a1", "name": "Spotify"},
	{"app_id": "a2", "name": "Spotify Uninstaller"},
	{"app_id": "a3", "name": "Visual Studio Code"},
	{"app_id": "a4", "name": "Visual Studio Installer"},
	{"app_id": "a5", "name": "Google Chrome"},
	{"app_id": "a6", "name": "Chrome Remote Desktop"},
	{"app_id": "a7", "name": "Notepad"},
	{"app_id": "a8", "name": "Notepad++"},
	{"app_id": "a9", "name": "Reset this PC"},
	{"app_id": "a10", "name": "Backup and Restore"},
	{"app_id": "a11", "name": "Microsoft Edge"},
	{"app_id": "a12", "name": "Microsoft Edge Private Browsing"},
	{"app_id": "a13", "name": "Calculator"},
	{"app_id": "a14", "name": "Recovery Drive"},
	{"app_id": "a15", "name": "Malware Removal Tool"},
]


class Launcher:
	"""Answers apps.launch the way yuna-winhost does, and records what it was asked."""

	def __init__(self, result=None):
		self.launches, self.searches, self.result = [], [], result or {"launched": True, "window": {"title": "Spotify Free"}}

	async def call(self, cmd, timeout=12, **args):
		if cmd == "files.find":
			self.searches.append(args)
			return {"files": [{"name": "Resume 2026.pdf", "path": "C:\\Users\\me\\Documents\\Resume 2026.pdf", "modified": "2026-11-02T10:00:00"}]}
		if cmd == "apps.launch":
			self.launches.append(args)
			if isinstance(self.result, Exception):
				raise self.result
			return self.result
		return {}


def ready(rig, result=None):  # noqa: F811
	_, assistant, *_ = rig
	assistant.desktop = Launcher(result)
	assistant._apps, assistant._apps_at = list(APPS), time.time()
	return assistant


@pytest.mark.parametrize("said, expected", [
	("spotify", "Spotify"),  # an exact name beats the app that merely starts with it
	("Spotify", "Spotify"),
	("vs code", "Visual Studio Code"),  # an alias for the full name
	("vscode", "Visual Studio Code"),
	("chrome", "Google Chrome"),
	("notepad", "Notepad"),  # not Notepad++
	("calc", "Calculator"),  # the start of a name is enough
	("edge", "Microsoft Edge"),
])
async def test_the_spoken_name_picks_the_right_installed_app(rig, said, expected):  # noqa: F811
	assistant = ready(rig)
	found = await assistant.find_app(said)
	assert (found or {}).get("name") == expected


@pytest.mark.parametrize("said", ["uninstall spotify", "spotify uninstaller", "reset this pc", "backup and restore", "private browsing", "recovery drive", "removal tool", "visual studio installer repair"])
async def test_apps_that_remove_reset_or_repair_are_never_opened_by_a_spoken_name(rig, said):  # noqa: F811
	assistant = ready(rig)
	found = await assistant.find_app(said)
	assert found is None or not any(word in found["name"].lower() for word in ("uninstall", "reset", "restore", "backup", "private browsing", "repair")), found


async def test_opening_an_app_launches_exactly_the_one_that_matched(rig):  # noqa: F811
	assistant = ready(rig)
	result = await assistant.open_app("spotify")
	assert result["ok"] and result["say"] == "Spotify is open." and result["app"] == "Spotify"
	assert assistant.desktop.launches == [{"app_id": "a1", "name": "Spotify"}]
	assert assistant.context.last_app == "Spotify"


async def test_an_app_that_is_already_running_is_brought_forward_and_she_says_so(rig):  # noqa: F811
	assistant = ready(rig, {"already_running": True, "focused": True})
	assert (await assistant.open_app("notepad"))["say"] == "Notepad is already open; I brought it forward."
	assistant = ready(rig, {"already_running": True, "focused": False})
	assert "Windows wouldn't let me bring it to the front" in (await assistant.open_app("notepad"))["say"]


async def test_an_app_that_starts_but_shows_no_window_is_not_reported_as_open(rig):  # noqa: F811
	assistant = ready(rig, {"launched": False, "detail": "no window"})
	result = await assistant.open_app("calculator")
	assert not result["ok"] and "no window appeared yet" in result["say"]


async def test_an_app_that_is_not_installed_is_said_not_guessed(rig):  # noqa: F811
	assistant = ready(rig)
	result = await assistant.open_app("photoshop")
	assert not result["ok"] and "couldn't find an app called photoshop" in result["say"]
	assert assistant.desktop.launches == []


async def test_a_web_address_said_as_an_app_opens_the_website_instead(rig):  # noqa: F811
	assistant = ready(rig)
	opened = []

	async def website(site):
		opened.append(site)
		return {"ok": True, "say": "opened"}

	assistant.open_website = website
	await assistant.open_app("github.com")
	assert opened == ["github.com"] and assistant.desktop.launches == []


async def test_a_folder_name_opens_the_folder_not_an_app(rig):  # noqa: F811
	assistant = ready(rig)
	opened = []

	async def folder(name):
		opened.append(name)
		return {"ok": True, "say": "opened"}

	assistant.open_folder = folder
	await assistant.open_app("downloads")
	assert opened == ["downloads"] and assistant.desktop.launches == []


@pytest.mark.parametrize("said, searched", [
	("my resume", {"query": "resume", "extensions": [], "folders": False}),
	("the latest pdf", {"query": "", "extensions": ["pdf"], "folders": False}),
	("that spreadsheet", {"query": "", "extensions": ["xlsx", "xls", "csv", "ods"], "folders": False}),
	("last download", {"query": "download", "extensions": [], "folders": False}),
	("my project folder", {"query": "project", "extensions": [], "folders": True}),
])
async def test_opening_something_that_is_no_app_but_sounds_like_a_file_looks_for_the_file(rig, said, searched):  # noqa: F811
	"""Not 'I couldn't find an app called my resume'. Apps are looked for first, so 'my Photos' style names still open."""
	assistant = ready(rig)
	result = await assistant.open_app(said)
	assert result["ok"] and "Say open it" in result["say"]
	assert assistant.desktop.launches == []
	assert {k: assistant.desktop.searches[0][k] for k in searched} == searched


async def test_a_real_app_said_with_my_in_front_is_still_opened_as_an_app(rig):  # noqa: F811
	assistant = ready(rig)
	result = await assistant.open_app("my calculator")
	assert result["ok"] and assistant.desktop.launches == [{"app_id": "a13", "name": "Calculator"}] and assistant.desktop.searches == []
