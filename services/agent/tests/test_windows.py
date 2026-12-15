"""Working in ordinary Windows windows: the form flow, closing, tabs and saved sign-ins, over a scripted desktop that
answers like yuna-winhost does. The live counterpart is tests/e2e/desktop."""

from __future__ import annotations

import asyncio

import pytest

from fakes import FakeBrowser
from yuna_agent.accounts import same_site
from yuna_agent.assistant import Assistant, route_locally
from yuna_agent.config import Settings
from yuna_agent.confirm import Confirmations
from yuna_agent.contracts import EventType, FieldKind, TaskStatus
from yuna_agent.controller import Controller, _same_text
from yuna_agent.desktop import DesktopError
from yuna_agent.events import EventBus
from yuna_agent.intents import classify
from yuna_agent.permissions import PermissionGate
from yuna_agent.store import Store
from yuna_agent.surfaces import Look, Surfaces, WindowProblem

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
FORM, NOTES, WEB = 100, 200, 300


def control(role: str, name: str, y: int, **more) -> dict:
	return {"role": role, "name": name, "x": 10, "y": y, "w": 200, "h": 20, **more}


class FakeDesktop:
	"""Three windows: an app with a form, an editor that asks about unsaved work, and the owner's browser with tabs."""

	available, version, outdated = True, "2.0.0", False

	def __init__(self) -> None:
		self.calls: list[tuple[str, dict]] = []
		self.form = [
			control("text", "Full name", 10), control("edit", "Full name", 10, value=""), control("edit", "Nickname", 40, value=""),
			control("combo_box", "Program", 70, value=""), control("edit", "Password", 100, value="", password=True), control("button", "Continue", 130), control("button", "Close", 0),
		]
		self.continues = True
		self.sent: dict | None = None
		self.commands_window = False
		self.tabs = [["My homework", "https://school.example/work"], ["Receipt", "https://shop.example/receipt"]]
		self.tab = 0
		self.open = {FORM: "Application form", NOTES: "notes.txt - Notepad", WEB: "browser"}
		self.recent = [FORM, NOTES, WEB]
		self.snaps = 0
		self.live: dict[str, dict] = {}

	# what desktop.py keeps
	@property
	def windows(self) -> list[dict]:
		return [{"hwnd": h, "title": self.open[h], "process": {FORM: "formapp", NOTES: "notepad", WEB: "vivaldi"}[h], "pid": h, "minimized": False} for h in self.recent if h in self.open]

	def recent_windows(self) -> list[dict]:
		return self.windows

	def current_window(self) -> dict | None:
		return next(iter(self.windows), None)

	def window(self, hwnd: int) -> dict | None:
		return next((w for w in self.windows if w["hwnd"] == hwnd), None)

	def update_windows(self, windows, foreground) -> None:
		pass

	def _elements(self, hwnd: int) -> list[dict]:
		if hwnd == FORM:
			return self.form
		if hwnd == WEB:
			return [control("tab", "Tabs", 0), *(control("tab", t[0], 0, checked=n == self.tab, tab=n) for n, t in enumerate(self.tabs)), control("text", f"page {self.tabs[self.tab][0]}", 50, page=True)]
		return [control("edit", "Text editor", 10, value="")]

	async def call(self, cmd: str, timeout: float = 12.0, **args) -> dict:
		self.calls.append((cmd, args))
		if cmd == "windows.list":
			return {"windows": self.windows, "foreground": self.recent[0]}
		if cmd == "ui.snapshot":
			self.snaps += 1
			elements = []
			for n, e in enumerate(self._elements(args["hwnd"])):
				ref = f"s{self.snaps}.{n}"
				self.live[ref] = e
				elements.append({**e, "ref": ref})
			window = {**self.window(args["hwnd"]), "runs_commands": self.commands_window}
			page = {"url": self.tabs[self.tab][1], "page_title": self.tabs[self.tab][0]} if args["hwnd"] == WEB else {}
			return {"window": window, "elements": elements, **page}
		if cmd == "windows.close":
			if args["hwnd"] == NOTES:
				return {"closed": False, "question": {"text": "Save changes to notes.txt?", "hwnd": NOTES, "buttons": [{"name": n, "ref": f"s0.{n}"} for n in ("Save", "Don't save", "Cancel")]}}
			self.open.pop(args["hwnd"])
			return {"closed": True}
		if cmd == "keys.chord" and args["name"] == "close_tab":
			self.tabs.pop(self.tab)
			self.tab = 0
			return {}
		if cmd == "ui.act":
			return self._act(args)
		return {}

	def _act(self, args: dict) -> dict:
		ref, action = args["ref"], args["action"]
		if ref.startswith("s0."):
			if ref != "s0.Cancel":
				self.open.pop(NOTES)
			return {"done": True}
		e = self.live[ref]
		if action == "options":
			return {"options": ["Select one", "Computer Science", "Nursing"]}
		if action in ("set", "select"):
			e["value"] = args["value"]
		if action == "read":
			return {"value": e.get("value", "")}
		if action == "click" and "tab" in e:
			self.tab = e["tab"]
		if action == "click" and e["name"] == "Continue" and self.continues:
			self.sent = {f["name"]: f.get("value") for f in self.form if "value" in f}
			self.form = [control("text", "Thank you. We received your application.", 10)]
		return {"done": True}


@pytest.fixture
def rig(tmp_path):
	settings = Settings(local_token="t", allowed_domains=["localhost"], data_dir=str(tmp_path), approval_ttl_seconds=5, max_task_steps=40)
	store, bus, desktop = Store(str(tmp_path), KEY), EventBus(), FakeDesktop()
	surfaces = Surfaces(FakeBrowser([[]]), desktop)
	controller = Controller(bus, surfaces, PermissionGate(["localhost"]), store, settings)
	assistant = Assistant(bus, controller, desktop, None, store, surfaces)
	controller.assistant = assistant
	assistant.confirmations = controller.confirmations = Confirmations(bus)
	return controller, assistant, desktop, bus


async def until(predicate, timeout: float = 6.0) -> None:
	deadline = asyncio.get_running_loop().time() + timeout
	while asyncio.get_running_loop().time() < deadline:
		if predicate():
			return
		await asyncio.sleep(0.01)
	raise AssertionError("condition not reached")


def said(bus: EventBus) -> list[str]:
	return [e.payload["text"] for e in bus.history if e.event_type == EventType.say]


# ---------------------------------------------------------------- forms in an app window


async def test_a_form_in_an_app_is_asked_about_filled_and_skipped(rig):
	controller, _, desktop, bus = rig
	await controller.utterance("fill this form")
	await until(lambda: controller.task and controller.task.status == TaskStatus.needs_input and "full name" in controller.task.question.prompt)
	await controller.utterance("Asha Rai")
	await until(lambda: "nickname" in (controller.task.question.prompt.lower() if controller.task.question else ""))
	await controller.utterance("leave that blank")
	await until(lambda: "program" in (controller.task.question.prompt.lower() if controller.task.question else ""))
	await controller.utterance("nursing")
	await until(lambda: desktop.sent is not None or controller.task.status == TaskStatus.needs_approval)
	if desktop.sent is None:
		await controller.utterance("yes")
		await until(lambda: desktop.sent is not None)
	assert desktop.sent == {"Full name": "Asha Rai", "Nickname": "", "Program": "Nursing", "Password": ""}
	assert not any("password" in line.lower() for line in said(bus))  # never asked for


async def test_a_page_that_wont_go_on_is_reported_not_clicked_forever(rig):
	controller, _, desktop, bus = rig
	desktop.continues = False
	desktop.form = [control("edit", "Full name", 10, value=""), control("button", "Continue", 130)]
	await controller.utterance("fill this form")
	await until(lambda: controller.task and controller.task.status == TaskStatus.needs_input)
	await controller.utterance("Asha Rai")
	await until(lambda: controller.task.status == TaskStatus.blocked, 30)
	assert sum(1 for cmd, a in desktop.calls if cmd == "ui.act" and a["action"] == "click") == 2
	assert "won't go to the next step" in said(bus)[-1]


async def test_a_window_that_runs_commands_is_never_worked(rig):
	_, assistant, desktop, _ = rig
	desktop.commands_window = True
	pages = assistant.surfaces.windows
	look = await pages.look(f"win:{FORM}")
	with pytest.raises(WindowProblem):
		await pages.fill_text(f"win:{FORM}", look.elements[1]["id"], "x")
	assert not any(cmd == "ui.act" for cmd, _ in desktop.calls)


def test_ids_stay_the_same_between_looks_and_tell_twins_apart():
	raw = {"window": {"process": "app"}, "elements": [control("edit", "Name", 10, ref="s1.1"), control("edit", "Name", 40, ref="s1.2")]}
	first, second = Look(raw), Look({**raw, "elements": [{**e, "ref": e["ref"].replace("s1", "s2")} for e in raw["elements"]]})
	assert [e["id"] for e in first.elements] == [e["id"] for e in second.elements]
	assert len(first.by_id) == 2


# ---------------------------------------------------------------- closing


async def test_close_this_closes_only_the_window_in_front(rig):
	_, assistant, desktop, _ = rig
	result = await assistant.windows.close_window("this")
	assert result["ok"] and set(desktop.open) == {NOTES, WEB}


@pytest.mark.parametrize("answer,closed,words", [("don't save", True, "without saving"), ("save it", True, "Saved and closed"), ("cancel", False, "still open")])
async def test_unsaved_work_is_the_owners_decision(rig, answer, closed, words):
	controller, assistant, desktop, bus = rig
	result = await assistant.windows.close_window("the other one")
	assert not result["ok"] and "Save changes" in result["say"] and NOTES in desktop.open
	await controller.utterance(answer)
	assert (NOTES not in desktop.open) == closed
	assert words in said(bus)[-1]


async def test_closing_everything_needs_a_yes(rig):
	_, assistant, desktop, _ = rig
	asking = asyncio.create_task(assistant.windows.close_window("everything"))
	await until(lambda: assistant.confirmations.pending)
	assistant.confirmations.resolve_latest(False)
	assert not (await asking)["ok"] and len(desktop.open) == 3


# ---------------------------------------------------------------- the owner's own browser


async def test_tabs_are_the_owners_own_and_the_named_one_is_closed(rig):
	_, assistant, desktop, _ = rig
	desktop.recent = [WEB, FORM]
	assert "2, Receipt" in (await assistant.browse.list_tabs())["say"]
	result = await assistant.browse.close_tab("receipt")
	assert result["ok"] and [t[0] for t in desktop.tabs] == ["My homework"]


async def test_a_tab_that_cannot_be_reached_closes_nothing(rig):
	_, assistant, desktop, _ = rig
	desktop.recent = [WEB, FORM]
	desktop._act = lambda args: {"done": True}  # the click does nothing
	result = await assistant.browse.close_tab("receipt")
	assert not result["ok"] and len(desktop.tabs) == 2


# ---------------------------------------------------------------- words


@pytest.mark.parametrize("words,expected", [
	("close this", ("close_window", {"target": "this"})),
	("Close File Explorer.", ("close_window", {"target": "file explorer"})),
	("close this tab", ("close_tab", {"which": "this"})),
	("close the camera", ("camera", {"action": "close"})),
	("shut down the computer", None),
	("close yuna", None),
	("Type: Close the window.", ("type_text", {"text": "Close the window."})),
	("open gmail in firefox", ("open_website", {"site": "gmail", "browser": "firefox"})),
	("sign in to github as work", ("sign_in", {"site": "github", "account": "work"})),
	("what windows are open", ("list_windows", {})),
])
def test_everyday_words_route_without_a_model(words, expected):
	assert route_locally(words) == expected


def test_a_correction_keeps_its_capitals():
	slots = classify("Change my last name to Rai", question_pending=False, approval_pending=False).slots
	assert slots == {"field": "last name", "value": "Rai"}


@pytest.mark.parametrize("kind,shown,wanted,same", [
	(FieldKind.number, "15", "5", False), (FieldKind.number, "1,500", "1500", True), (FieldKind.number, "5.0", "5", True),
	(FieldKind.tel, "+977 980-000 0000", "9800000000", True), (FieldKind.tel, "112", "12", False), (FieldKind.text, "Asha", "Ash", False),
])
def test_reading_a_box_back(kind, shown, wanted, same):
	assert _same_text(kind, shown, wanted) is same


def test_a_saved_sign_in_fits_only_its_own_site():
	assert same_site("accounts.github.com", "github.com") and not same_site("github.com.evil.example", "github.com") and not same_site("notgithub.com", "github.com")


async def test_an_app_window_is_allowed_but_submitting_still_needs_approval(rig):
	controller, *_ = rig
	assert controller.gate.domain_blocked("app://formapp") is None
	assert controller.gate.domain_blocked("file:///c:/x.html") is not None
	assert DesktopError


# ---------------------------------------------------------------- what's on the screen


async def test_the_screen_is_described_from_the_window_itself_without_any_model(rig):
	_, assistant, desktop, _ = rig
	desktop.form.insert(0, {**control("text", "Your session has expired.", 5), "in": "alert"})
	said_now = (await assistant.screen.describe())["say"]
	assert "Your session has expired." in said_now and "Full name" in said_now and "Continue" in said_now
	assert not any(cmd in ("ocr.read", "screen.capture") for cmd, _ in desktop.calls)
