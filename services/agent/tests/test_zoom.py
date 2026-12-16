"""Yuna's glass zoom: the words for it, and finding the thing the user named."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from yuna_agent.assistant import route_locally as route
from yuna_agent.desktop import COMMANDS
from yuna_agent.zoom import ZoomSkill


@pytest.mark.parametrize(("said", "args"), [
	("section 3", {"action": "on", "section": "3"}),
	("place zoom in section one", {"action": "on", "section": "one"}),
	("place zoom in the middle", {"action": "on", "section": "middle"}),
	("middle", {"action": "on", "section": "middle"}),
	("magnify the bottom right", {"action": "on", "section": "bottom right"}),
	("show zoom sections", {"action": "sections"}),
	("place the zoom", {"action": "sections"}),
	("magnify", {"action": "on"}),
	("magnify this", {"action": "on"}),
	("magnify the search box", {"action": "on", "target": "search box"}),
	("zoom in more", {"action": "closer"}),
	("stop zooming", {"action": "off"}),
])
def test_words_for_the_glass_zoom(said, args):
	assert route(said) == ("zoom", args)


@pytest.mark.parametrize("said", ["turn on the magnifier", "turn off the magnifier", "magnify the cursor", "magnify the screen", "invert colours"])
def test_windows_magnifier_keeps_the_words_that_name_it(said):
	assert route(said)[0] == "magnifier"


class Desktop:
	def __init__(self, elements=(), lines=()):
		self.asked, self.elements, self.lines = [], list(elements), list(lines)

	def current_window(self):
		return {"hwnd": 7}

	async def call(self, cmd, timeout=12, **args):
		self.asked.append((cmd, args))
		if cmd == "ui.snapshot":
			return {"elements": self.elements}
		if cmd == "ocr.read":
			return {"lines": self.lines}
		return {"on": True, "mode": args["mode"], "level": 250}


def skill(**seen):
	desktop = Desktop(**seen)
	return ZoomSkill(SimpleNamespace(desktop=desktop, context=SimpleNamespace(foreground={}))), desktop


async def test_a_named_control_is_enlarged_where_it_is():
	zoom, desktop = skill(elements=[{"name": "Search or start a new chat", "x": 10, "y": 20, "w": 300, "h": 40}, {"name": "Send", "x": 1, "y": 1, "w": 1, "h": 1}])
	assert (await zoom.zoom("on", target="search box"))["ok"]
	assert desktop.asked[-1] == ("zoom", {"mode": "rect", "rect": {"x": 10, "y": 20, "w": 300, "h": 40}, "label": "search box"})


async def test_words_on_screen_are_found_when_no_control_is_called_that():
	zoom, desktop = skill(lines=[{"text": "An error occurred while saving", "x": 5, "y": 6, "w": 200, "h": 20}])
	assert (await zoom.zoom("on", target="error"))["ok"] and desktop.asked[-1][1]["rect"]["x"] == 5


async def test_what_is_not_there_is_not_guessed_and_the_sections_are_offered():
	zoom, desktop = skill()
	result = await zoom.zoom("on", target="unicorn")
	assert not result["ok"] and desktop.asked[-1] == ("zoom", {"mode": "grid"})


@pytest.mark.parametrize(("said", "sent"), [("1", "1"), ("three", "3"), ("the middle", "middle"), ("top left", "1"), ("bottom right corner", "6")])
async def test_places_are_named_the_way_people_say_them(said, sent):
	zoom, desktop = skill()
	assert (await zoom.zoom("on", section=said))["ok"] and desktop.asked[-1][1] == {"mode": "section", "section": sent}


def test_the_agent_and_the_app_allow_the_same_windows_actions():
	shell = Path(__file__).resolve().parents[3] / "apps/desktop/src/main/desktop.ts"
	table = shell.read_text(encoding="utf-8").split("export const DESKTOP_COMMANDS = {", 1)[1].split("} as const;", 1)[0]
	names = {a or b for a, b in re.findall(r"^\t(?:'([\w.]+)'|(\w+)):", table, re.M)}
	assert names == COMMANDS
