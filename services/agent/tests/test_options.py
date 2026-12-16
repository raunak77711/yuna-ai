"""Timers, settings by voice, permission modes, and how spoken answers become form values."""

from __future__ import annotations

import asyncio

import pytest

from yuna_agent.desktop import DesktopBridge, DesktopError
from yuna_agent.events import EventBus

from test_windows import control, rig, said, until  # noqa: F401 - rig is a fixture
from yuna_agent.assistant import route_locally
from yuna_agent.contracts import FieldKind, ObservedField, TaskStatus
from yuna_agent.matcher import spoken_date, tidy_answer
from yuna_agent.options import GRANTS, PROFILES, standing_grant
from yuna_agent.surfaces import Look, _buttons
from yuna_agent.timers import seconds, spoken


# ---------------------------------------------------------------- timers


@pytest.mark.parametrize("words,total", [
	("10 minutes", 600), ("an hour and a half", 5400), ("1 hour 30 minutes", 5400), ("half an hour", 1800), ("ninety seconds", 90), ("twenty five minutes", 1500), ("a couple of minutes", 120), ("soon", 0),
])
def test_durations(words, total):
	assert seconds(words) == total


@pytest.mark.parametrize("words,expected", [
	("set a timer for 10 minutes", ("set_timer", {"duration": "10 minutes"})),
	("set a 5 minute timer", ("set_timer", {"duration": "5 minute"})),
	("set a 5 minute tea timer", ("set_timer", {"duration": "5 minute", "name": "tea"})),
	("start a pasta timer for eight minutes", ("set_timer", {"duration": "eight minutes", "name": "pasta"})),
	("set a timer for 20 minutes called laundry", ("set_timer", {"duration": "20 minutes", "name": "laundry"})),
	("how long is left on the pasta timer", ("timer_status", {"which": "pasta"})),
	("how much time is left", ("timer_status", {"which": ""})),
	("stop the pasta timer", ("cancel_timer", {"which": "pasta"})),
	("cancel all timers", ("cancel_timer", {"which": "all"})),
	("add 2 minutes to the pasta timer", ("change_timer", {"duration": "2 minutes", "which": "pasta", "less": False})),
	("set a reminder to call mum in 10 minutes", ("set_reminder", {"request": "set a reminder to call mum in 10 minutes"})),
	("use dark mode", ("change_setting", {"key": "theme", "value": "dark"})),
	("speak slower", ("change_setting", {"key": "speechRate", "value": "down"})),
	("turn off captions", ("change_setting", {"key": "captions", "value": "off"})),
	("turn captions on", ("change_setting", {"key": "captions", "value": "on"})),
	("turn on hands free mode", ("permission_profile", {"name": "hands-free"})),
	("open bluetooth settings", ("windows_settings", {"page": "bluetooth"})),
	("remember my answers", ("remember_answers", {})),
])
def test_words_route_without_a_model(words, expected):
	assert route_locally(words) == expected


async def test_named_timers_run_together_ring_and_snooze(rig):  # noqa: F811
	controller, assistant, _, bus = rig
	assistant.timers.ring_again = (0.2, 0.2)
	await assistant.timers.set_timer("10 minutes", "pasta")
	await assistant.timers.set_timer("0.2 seconds".replace("0.2", "1"), "tea")
	assert "left on pasta" in (await assistant.timers.timer_status("pasta"))["say"]
	assert [t["name"] for t in assistant.timers.timers] == ["tea", "pasta"]
	await until(lambda: "Your tea timer is done." in said(bus), 3)
	await controller.utterance("snooze for 5 minutes")
	assert assistant.timers.ringing is None and [t["name"] for t in assistant.timers.timers] == ["tea", "pasta"]
	assert "Which one" in (await assistant.timers.cancel_timer())["say"]
	assert (await assistant.timers.cancel_timer("all"))["ok"] and not assistant.timers.timers


async def test_a_timer_survives_a_restart(rig):  # noqa: F811
	_, assistant, *_ = rig
	await assistant.timers.set_timer("30 minutes", "bread")
	assistant.timers._task.cancel()
	assistant.timers._timers = None  # a new process reads them back
	assert assistant.timers.timers[0]["name"] == "bread"


async def test_a_timer_can_be_set_in_the_middle_of_a_form(rig):  # noqa: F811
	controller, assistant, *_ = rig
	await controller.utterance("fill this form")
	await until(lambda: controller.task and controller.task.status == TaskStatus.needs_input)
	await controller.utterance("set a timer for 10 minutes")
	assert len(assistant.timers.timers) == 1 and controller.task.status == TaskStatus.needs_input and not controller.task.decisions


def test_spoken_durations():
	assert (spoken(90), spoken(3600), spoken(5400), spoken(1)) == ("1 minute and 30 seconds", "1 hour", "1 hour and 30 minutes", "1 second")


# ---------------------------------------------------------------- settings and permission modes


async def test_a_setting_is_reported_as_the_app_really_has_it(rig):  # noqa: F811
	_, assistant, desktop, _ = rig
	async def stubborn(cmd, timeout=12, **args):
		return {"settings": {"speechRate": 1.0}} if cmd == "settings.get" else {"value": "dark" if args["key"] == "theme" else args["value"]}
	desktop.call = stubborn
	assert not (await assistant.options.change_setting("theme", "light"))["ok"]
	assert (await assistant.options.change_setting("speechRate", "up"))["say"] == "Faster now."


async def test_a_permission_goes_on_only_after_a_yes(rig):  # noqa: F811
	_, assistant, desktop, _ = rig
	asked = []
	async def no(kind, *a, **k):
		asked.append(kind)
		return False
	sent = []
	async def call(cmd, timeout=12, **args):
		sent.append(cmd)
		return {"settings": {"allowCamera": False}} if cmd == "settings.get" else {"value": args.get("value")}
	assistant.confirmations.ask, desktop.call = no, call
	assert not (await assistant.options.change_setting("allowCamera", "on"))["ok"] and asked == ["permission"] and "permission.grant" not in sent
	assert (await assistant.options.change_setting("allowCamera", "off"))["ok"]
	assert not (await assistant.options.change_setting("ambientWake", "on"))["ok"] and asked == ["permission", "setting"]
	assert not (await assistant.options.permission_profile("hands-free"))["ok"] and assistant.options.profile() == "standard"


@pytest.mark.parametrize("answer", [True, False])
async def test_a_refused_action_asks_and_is_tried_again_on_a_yes(answer):
	bridge, sent = DesktopBridge(EventBus()), []

	async def shell(cmd, timeout=12, **args):
		sent.append(cmd)
		if cmd == "files.find" and "permission.grant" not in sent:
			raise DesktopError("File access is off in Settings → Permissions.")
		return {"done": cmd}

	async def permit(key):
		assert key == "allowFiles"
		return answer

	bridge._call, bridge.permit = shell, permit
	if answer:
		assert await bridge.call("files.find") == {"done": "files.find"} and sent == ["files.find", "permission.grant", "files.find"]
	else:
		with pytest.raises(DesktopError):
			await bridge.call("files.find")
		assert sent == ["files.find"]


def test_no_mode_ever_answers_for_sending_buying_uploading_or_settings():
	assert set(GRANTS) == set(PROFILES)
	for profile in PROFILES:
		for kind in ("publish", "cart_add", "site_upload", "upload", "forget_account", "setting", "permission_profile", "clipboard_read", "visual_click", "folder_recycle_contents"):
			assert not standing_grant(profile, kind)
	assert not standing_grant("standard", "site") and standing_grant("trusted", "site") and not standing_grant("trusted", "camera")


# ---------------------------------------------------------------- answers and the fictional person


@pytest.mark.parametrize("words,iso", [("4 March 2006", "2006-03-04"), ("March 4th, 2006", "2006-03-04"), ("the 4th of march 2006", "2006-03-04"), ("25/3/2006", "2006-03-25"), ("3/4/2006", None), ("31 February 2006", None), ("2006-03-04", "2006-03-04")])
def test_spoken_dates(words, iso):
	assert spoken_date(words) == iso


@pytest.mark.parametrize("kind,label,words,value", [
	(FieldKind.email, "Email", "asha dot rai at example dot com", "asha.rai@example.com"), (FieldKind.text, "Email address", "Asha@Example.com", "Asha@Example.com"),
	(FieldKind.tel, "Phone", "nine eight zero one two three", "980123"), (FieldKind.text, "Motto", "dot dot dash", "dot dot dash"),
])
def test_spoken_answers_fit_their_field(kind, label, words, value):
	assert tidy_answer(ObservedField(field_id="f", label=label, kind=kind), words) == value


async def test_the_fictional_person_never_fills_a_real_form_and_answers_can_be_kept(rig):  # noqa: F811
	controller, _, desktop, bus = rig
	controller.store.seed_demo_profile_if_empty()
	desktop.form = [control("edit", "Email", 10, value=""), control("button", "Continue", 130)]
	await controller.utterance("fill this form")
	await until(lambda: controller.task and controller.task.status == TaskStatus.needs_input)
	await controller.utterance("asha dot rai at example dot com")
	await until(lambda: desktop.sent is not None)
	assert desktop.sent == {"Email": "asha.rai@example.com"}
	assert controller.remember_answers()["ok"]
	assert controller.store.approved_values(demo=False) == {"email": "asha.rai@example.com"}
	await asyncio.sleep(0)


# ---------------------------------------------------------------- from the security review


def test_a_browser_whose_address_cannot_be_read_is_not_an_app(rig):  # noqa: F811
	controller, *_ = rig
	look = Look({"window": {"process": "chrome"}, "elements": []})
	assert controller.gate.domain_blocked(look.url) and controller.gate.capability_missing(look.url, "fill")


def test_the_same_button_on_another_site_is_another_element():
	here, there = (Look({"url": f"https://{site}/x", "window": {"process": "chrome"}, "elements": [control("button", "OK", 10, page=True, ref="s1.1")]}) for site in ("a.example", "b.example"))
	assert here.elements[0]["id"] != there.elements[0]["id"]


def test_continue_to_payment_is_not_a_next_button():
	look = Look({"window": {"process": "app"}, "elements": [control("button", n, 10, ref=f"s1.{i}") for i, n in enumerate(("Continue", "Continue and pay", "Next: send application", "Back to payment"))]})
	assert [b.kind for b in _buttons(look)] == ["next", "submit", "submit", "back"]


async def test_a_spoken_double_click_gets_the_same_approval_as_a_click(rig):  # noqa: F811
	_, assistant, desktop, _ = rig
	desktop.form = [control("button", "Delete account", 10)]
	clicked = []
	async def approve_first(name):
		clicked.append(name)
		return {"ok": False, "say": "asked"}
	assistant.web.click_element = approve_first
	await assistant.windows.mouse("double_click", "delete account")
	await assistant.windows.mouse("click", "delete account")
	assert len(clicked) == 2 and not any(cmd == "mouse" for cmd, _ in desktop.calls)


async def test_what_a_mode_allows_by_itself_ends_with_the_mode(rig):  # noqa: F811
	from yuna_agent.sites import SiteAccess

	controller, assistant, *_ = rig
	sites = controller.gate.sites = SiteAccess(controller.store)
	controller.confirmations.standing = lambda kind: standing_grant(assistant.options.profile(), kind)
	controller.store.set_setting("permission_profile", "trusted")
	assert await controller.allow_site("https://news.example/x") and sites.allows("https://news.example/y", "click")
	assert not sites.list() and not sites.allows("https://news.example/y", "submit")
	await assistant.options.permission_profile("standard")
	assert not sites.allows("https://news.example/y", "click")
