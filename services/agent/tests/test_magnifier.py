"""Windows' Magnifier by voice: each change is asked of Windows and then checked against what Windows reports, so she never
says 'Magnifier is at 300 percent' unless it is."""

from types import SimpleNamespace

import pytest

from yuna_agent.magnify import MagnifierSkill


class Windows:
	"""Magnifier as Windows reports it. `obeys` False: it turns on but ignores every change."""

	def __init__(self, on=False, level=100, inverted=False, view="full_screen", obeys=True, starts=True):
		self.state = {"on": on, "level": level, "inverted": inverted, "view": view, "follow": "mouse"}
		self.obeys, self.starts, self.asked = obeys, starts, []

	async def call(self, cmd, timeout=12, **args):
		assert cmd == "magnifier"
		self.asked.append(args)
		if args and self.obeys:
			if args.get("on") is False:
				self.state["on"] = False
			else:
				if not self.starts:
					return dict(self.state)
				self.state.update(args)
		elif args.get("on") and not self.starts:
			return dict(self.state)
		elif args.get("on") and not self.state["on"]:
			self.state["on"] = True
		return dict(self.state)


def skill(**windows):
	desktop = Windows(**windows)
	return MagnifierSkill(SimpleNamespace(desktop=desktop)), desktop


async def test_turning_it_on_starts_at_a_useful_zoom_not_at_one_hundred_percent():
	magnifier, windows = skill()
	result = await magnifier.magnifier("on")
	assert result == {"ok": True, "say": "Magnifier is at 200 percent."} and windows.asked[-1] == {"on": True, "level": 200}


async def test_already_zoomed_in_stays_where_it_is():
	magnifier, windows = skill(on=True, level=400)
	await magnifier.magnifier("on")
	assert "level" not in windows.asked[-1]


@pytest.mark.parametrize(("action", "start", "asked"), [("closer", 200, 300), ("farther", 300, 200), ("closer", 1600, 1600), ("farther", 100, 100), ("closer", 1550, 1600)])
async def test_closer_and_farther_step_by_one_hundred_within_windows_own_limits(action, start, asked):
	magnifier, windows = skill(on=True, level=start)
	await magnifier.magnifier(action)
	assert windows.asked[-1]["level"] == asked


@pytest.mark.parametrize(("said", "asked"), [(3, 300), (16, 1600), (250, 250), (5000, 1600), (50, 100)])
async def test_a_small_number_is_a_multiple_and_a_large_one_is_a_percent(said, asked):
	magnifier, windows = skill()
	await magnifier.magnifier("on", level=said)
	assert windows.asked[-1]["level"] == asked


async def test_the_view_and_what_it_follows_are_passed_on_and_a_lens_is_said():
	magnifier, windows = skill()
	result = await magnifier.magnifier("on", view="cursor", follow="focus")
	assert windows.asked[-1]["view"] == "lens" and windows.asked[-1]["follow"] == "focus" and "as a lens around the cursor" in result["say"]


async def test_a_view_she_does_not_know_is_not_sent():
	magnifier, windows = skill()
	await magnifier.magnifier("on", view="sideways")
	assert "view" not in windows.asked[-1]


async def test_turning_it_off_is_only_said_when_windows_says_it_is_off():
	magnifier, _ = skill(on=True)
	assert (await magnifier.magnifier("off")) == {"ok": True, "say": "Magnifier is off."}
	magnifier, windows = skill(on=True, obeys=False)
	result = await magnifier.magnifier("off")
	assert not result["ok"] and "Windows and Escape" in result["say"]


async def test_colours_are_inverted_and_restored_and_said_as_such():
	magnifier, windows = skill(on=True)
	assert (await magnifier.magnifier("invert"))["say"] == "Colours are inverted." and windows.state["inverted"] is True
	assert (await magnifier.magnifier("normal_colours"))["say"] == "Colours are back to normal." and windows.state["inverted"] is False


async def test_a_magnifier_that_will_not_start_is_not_reported_as_on():
	magnifier, _ = skill(starts=False)
	result = await magnifier.magnifier("on")
	assert not result["ok"] and result["say"] == "Windows Magnifier didn't start."


async def test_a_change_windows_did_not_take_is_not_claimed():
	magnifier, windows = skill(on=True, level=200)

	async def ignores_the_level(cmd, timeout=12, **args):
		windows.asked.append(args)
		return {**windows.state, "on": True}  # on, but still 200

	magnifier.a.desktop.call = ignores_the_level
	result = await magnifier.magnifier("closer")
	assert not result["ok"] and "didn't take that change" in result["say"]
