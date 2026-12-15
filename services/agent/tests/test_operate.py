"""Grounded visual control: the geometry from a picture to the screen, and the observe-act-verify-recover ladder."""

import base64

import pytest

from yuna_agent.desktop import DesktopError
from yuna_agent.grounding import THUMB_H, THUMB_W, Grab, changed_near, difference
from yuna_agent.operate import Operator, agrees

FLAT = bytes([40]) * (THUMB_W * THUMB_H)


def grab_result(**overrides) -> dict:
	result = {"hwnd": 77, "pid": 9, "process": "spotify", "title": "Spotify Premium", "rect": {"x": 100, "y": 50, "w": 1600, "h": 900},
		"dpi": 120, "scale": 0.5, "width": 800, "height": 450, "foreground": True, "covered": False, "thumb": base64.b64encode(FLAT).decode()}
	result.update(overrides)
	return result


# ---------------------------------------------------------------------------------------------- geometry


def test_a_picture_point_maps_to_the_screen_with_the_windows_real_geometry():
	grab = Grab.from_result(grab_result())
	assert grab.to_screen(0, 0) == (100, 50)
	assert grab.to_screen(400, 225) == (900, 500)  # the picture is half size: one picture pixel is two screen pixels
	assert grab.windows_scaling == 1.25


def test_a_box_centre_lands_on_the_target_on_a_monitor_left_of_the_main_one():
	grab = Grab.from_result(grab_result(rect={"x": -1920, "y": 0, "w": 1920, "h": 1080}, scale=0.8, width=1536, height=864))
	# [ymin, xmin, ymax, xmax] in thousandths: the middle of the window
	assert grab.point_for_box([450, 450, 550, 550]) == (-960, 540)


def test_unbelievable_boxes_are_refused():
	grab = Grab.from_result(grab_result())
	assert grab.point_for_box([0, 0, 1000, 1000]) is None  # "the whole window" is not a target
	assert grab.point_for_box([500, 500, 400, 600]) is None  # upside down
	assert grab.point_for_box([10, 10, 20, 1200]) is None  # outside the picture
	assert grab.point_for_box([0, 0, 1, 1]) is None  # on the resize border
	assert grab.point_for_box([1, 2, 3]) is None


def test_the_guard_carries_the_window_as_it_was_seen():
	grab = Grab.from_result(grab_result())
	assert grab.expect() == {"expect_hwnd": 77, "expect_rect": {"x": 100, "y": 50, "w": 1600, "h": 900}, "require_foreground": True}


def test_thumbprint_differences():
	changed = bytearray(FLAT)
	changed[THUMB_W * 9 + 16] = 200  # one cell in the middle lit up (a row under the pointer)
	grab = Grab.from_result(grab_result())
	assert difference(FLAT, FLAT) == 0
	assert 0 < difference(FLAT, bytes(changed)) < 0.01  # too small to count overall...
	assert changed_near(FLAT, bytes(changed), grab, 900, 500) > 0.5  # ...but plain right where the pointer was
	assert changed_near(FLAT, bytes(changed), grab, 150, 80) == 0
	assert difference(FLAT, FLAT[:-1]) == 1.0  # a resized window


def test_what_was_seen_agrees_with_what_was_asked():
	assert agrees("the play button for Blinding Lights", "Play Blinding Lights")
	assert not agrees("the play button", "Search box")


# ---------------------------------------------------------------------------------------------- the ladder


class FakeDesktop:
	def __init__(self) -> None:
		self.calls: list[tuple[str, dict]] = []
		self.lines: list[dict] = []
		self.thumb = FLAT
		self.change_on_click = True
		self.refusals: list[str] = []
		self.rect = {"x": 100, "y": 50, "w": 1600, "h": 900}

	async def call(self, cmd: str, timeout: float = 0, **args):
		self.calls.append((cmd, args))
		if cmd == "screen.grab":
			result = grab_result(rect=dict(self.rect), thumb=base64.b64encode(self.thumb).decode())
			if args.get("picture", True):
				result["png_b64"] = base64.b64encode(b"\x89PNG fake").decode()
			return result
		if cmd == "ocr.read":
			return {"lines": self.lines}
		if cmd == "mouse":
			if self.refusals:
				raise DesktopError(self.refusals.pop(0))
			if args["action"] == "click" and self.change_on_click:
				self.thumb = bytes([200]) * len(FLAT)
			return {"x": args["x"], "y": args["y"]}
		return {}

	def clicks(self) -> list[dict]:
		"""Pointer actions that act on something (the scrolling done while looking is in mouse_calls)."""
		return [args for cmd, args in self.calls if cmd == "mouse" and args["action"] != "scroll"]

	def mouse_calls(self) -> list[dict]:
		return [args for cmd, args in self.calls if cmd == "mouse"]


class FakeBrain:
	def __init__(self, box=None) -> None:
		self.box = box
		self.asked: list[str] = []

	def ready(self, role):
		return (True, "")

	async def locate(self, png, query):
		self.asked.append(query)
		return self.box


class FakeConfirmations:
	def __init__(self, answer: bool) -> None:
		self.answer = answer
		self.questions: list[str] = []

	async def ask(self, kind, title, details, danger=False):
		self.questions.append(title)
		return self.answer


class Assistant:
	def __init__(self, desktop, brain=None, yes=True) -> None:
		self.desktop = desktop
		self.brain = brain or FakeBrain()
		self.confirmations = FakeConfirmations(yes)
		self.controller = None


def operator(desktop, **kw) -> Operator:
	op = Operator(Assistant(desktop, **kw))
	op.settle_s, op.poll_s = 0.3, 0.01
	return op


@pytest.mark.asyncio
async def test_text_found_by_ocr_is_clicked_at_its_centre_with_the_window_guard_and_verified():
	desktop = FakeDesktop()
	desktop.lines = [{"text": "Settings", "x": 300, "y": 200, "w": 100, "h": 20}, {"text": "Save changes", "x": 1000, "y": 700, "w": 140, "h": 30}]
	outcome = await operator(desktop).operate(77, "save changes")
	assert outcome.ok and outcome.acted and outcome.changed and outcome.how == "text"
	click = desktop.clicks()[0]
	assert (click["x"], click["y"]) == (1070, 715)
	assert click["expect_hwnd"] == 77 and click["expect_rect"] == desktop.rect and click["require_foreground"]


@pytest.mark.asyncio
async def test_not_readable_then_found_by_sight_and_grounded_in_the_picture():
	desktop = FakeDesktop()
	brain = FakeBrain({"found": True, "label": "Play Blinding Lights", "box_2d": [400, 200, 440, 240], "confidence": 0.9})
	outcome = await operator(desktop, brain=brain).operate(77, "the play button for Blinding Lights", confirm="never")
	assert outcome.ok and outcome.how == "sight" and outcome.attempts[0] == "text: not found"
	click = desktop.clicks()[0]
	# picture 800x450 at scale 0.5 from (100, 50): box centre (176, 189) in the picture -> (452, 428) on screen
	assert (click["x"], click["y"]) == (452, 428)


@pytest.mark.asyncio
async def test_an_unsure_or_consequential_sight_click_asks_first_and_a_no_stops_it():
	desktop = FakeDesktop()
	brain = FakeBrain({"found": True, "label": "Send", "box_2d": [400, 200, 440, 240], "confidence": 0.95})
	op = operator(desktop, brain=brain, yes=False)
	outcome = await op.operate(77, "the arrow button", confirm="never")  # "never" cannot skip a consequential target
	assert not outcome.ok and desktop.clicks() == []
	assert "sends or changes something" in op.a.confirmations.questions[0]


@pytest.mark.asyncio
async def test_a_low_confidence_guess_is_never_clicked():
	desktop = FakeDesktop()
	brain = FakeBrain({"found": True, "label": "Play", "box_2d": [400, 200, 440, 240], "confidence": 0.4})
	outcome = await operator(desktop, brain=brain).operate(77, "play", confirm="never")
	assert not outcome.ok and desktop.clicks() == []


@pytest.mark.asyncio
async def test_a_window_that_moved_is_looked_at_again_and_the_click_retried_once():
	desktop = FakeDesktop()
	desktop.lines = [{"text": "Next", "x": 1000, "y": 700, "w": 60, "h": 30}]
	desktop.refusals = ["That window moved or changed size since I looked, so I didn't click."]
	outcome = await operator(desktop).operate(77, "next")
	assert outcome.ok and len(desktop.clicks()) == 2
	assert outcome.attempts[0].startswith("text: refused")


@pytest.mark.asyncio
async def test_retries_are_bounded():
	desktop = FakeDesktop()
	desktop.lines = [{"text": "Next", "x": 1000, "y": 700, "w": 60, "h": 30}]
	desktop.refusals = ["Something else is in the way at that spot, so I didn't click."] * 5
	outcome = await operator(desktop, brain=FakeBrain(None)).operate(77, "next")
	assert not outcome.ok and len(desktop.clicks()) == 2  # once, and once more after looking again: never a loop


@pytest.mark.asyncio
async def test_a_click_that_changed_nothing_is_reported_honestly_and_never_repeated():
	desktop = FakeDesktop()
	desktop.change_on_click = False
	desktop.lines = [{"text": "Shuffle", "x": 1000, "y": 700, "w": 60, "h": 30}]
	outcome = await operator(desktop).operate(77, "shuffle")
	assert outcome.acted and not outcome.changed and "nothing visibly changed" in outcome.say
	assert len(desktop.clicks()) == 1


@pytest.mark.asyncio
async def test_nothing_found_anywhere_means_no_click_and_an_honest_answer():
	desktop = FakeDesktop()
	outcome = await operator(desktop, brain=FakeBrain(None)).operate(77, "the purple dragon")
	assert not outcome.ok and desktop.clicks() == [] and "didn't click" in outcome.say


class ScrollingDesktop(FakeDesktop):
	"""The target only appears after the window has been scrolled down `after` times."""

	def __init__(self, after: int | None) -> None:
		super().__init__()
		self.after, self.offset = after, 0
		self.lines = [{"text": "Settings", "x": 300, "y": 200, "w": 100, "h": 20}]

	async def call(self, cmd, timeout=0, **args):
		if cmd == "mouse" and args["action"] == "scroll":
			self.calls.append((cmd, args))
			self.offset += -args["amount"]
			if self.after is not None and self.offset >= self.after * 5:
				self.lines = [{"text": "Download", "x": 600, "y": 500, "w": 120, "h": 30}]
			return {"x": args["x"], "y": args["y"]}
		return await super().call(cmd, timeout, **args)


@pytest.mark.asyncio
async def test_something_below_the_fold_is_found_by_scrolling_and_then_clicked():
	desktop = ScrollingDesktop(after=1)
	outcome = await operator(desktop).operate(77, "Download", sight=False)
	assert outcome.ok and outcome.how == "text"
	moves = [(a["action"], a.get("amount")) for a in desktop.mouse_calls()]
	assert moves == [("scroll", -5), ("click", None)]
	scroll = desktop.mouse_calls()[0]
	assert scroll["expect_hwnd"] == 77 and (scroll["x"], scroll["y"]) == (900, 500)  # the window's middle, grounded


@pytest.mark.asyncio
async def test_scrolling_is_bounded_and_the_window_is_put_back_when_nothing_was_found():
	desktop = ScrollingDesktop(after=None)
	outcome = await operator(desktop).operate(77, "Download", sight=False)
	assert not outcome.ok and "didn't click" in outcome.say
	amounts = [a["amount"] for a in desktop.mouse_calls() if a["action"] == "scroll"]
	assert amounts == [-5, -5, 10]  # two screens down, then back up exactly that far
	assert desktop.offset == 0 and not desktop.clicks()


@pytest.mark.asyncio
async def test_a_window_that_refuses_the_scroll_is_left_alone():
	desktop = ScrollingDesktop(after=1)
	real = desktop.call

	async def refusing(cmd, timeout=0, **args):
		if cmd == "mouse" and args["action"] == "scroll":
			raise DesktopError("That window isn't in front any more.")
		return await real(cmd, timeout, **args)

	desktop.call = refusing
	outcome = await operator(desktop).operate(77, "Download", sight=False)
	assert not outcome.ok and not desktop.clicks()


# ---------------------------------------------------------------------------------------------- the rails


class NoOcr(FakeDesktop):
	async def call(self, cmd, timeout=0, **args):
		if cmd == "ocr.read":
			self.calls.append((cmd, args))
			raise DesktopError("Windows OCR isn't available")
		return await super().call(cmd, timeout, **args)


class CoveredUntilFocusedTwice(FakeDesktop):
	"""Another window stays on top through the first focus (the one made before looking at all) and goes at the second."""

	focused = 0

	async def call(self, cmd, timeout=0, **args):
		result = await super().call(cmd, timeout, **args)
		if cmd == "windows.focus":
			self.focused += 1
		if cmd == "screen.grab":
			result["covered"] = self.focused < 2
		return result


class ClosesWhenClicked(FakeDesktop):
	async def call(self, cmd, timeout=0, **args):
		if cmd == "screen.grab" and any(name == "mouse" for name, _ in self.calls):
			raise DesktopError("That window is gone.")
		return await super().call(cmd, timeout, **args)


class FocusFails(FakeDesktop):
	async def call(self, cmd, timeout=0, **args):
		if cmd == "windows.focus":
			raise DesktopError("Windows wouldn't allow that")
		return await super().call(cmd, timeout, **args)


SIGHTED = {"found": True, "label": "Play", "box_2d": [400, 200, 440, 240], "confidence": 0.9}


@pytest.mark.asyncio
async def test_when_ocr_is_unavailable_the_picture_is_used_instead_of_giving_up():
	desktop = NoOcr()
	outcome = await operator(desktop, brain=FakeBrain(SIGHTED)).operate(77, "play", confirm="never")
	assert outcome.ok and outcome.how == "sight" and "text: not found" in outcome.attempts
	assert len(desktop.clicks()) == 1


@pytest.mark.asyncio
async def test_a_box_that_covers_most_of_the_window_is_not_a_target_and_nothing_is_clicked():
	desktop = FakeDesktop()
	brain = FakeBrain({"found": True, "label": "the whole window", "box_2d": [0, 0, 1000, 1000], "confidence": 0.99})
	outcome = await operator(desktop, brain=brain).operate(77, "the page", confirm="never")
	assert not outcome.ok and desktop.clicks() == []


@pytest.mark.asyncio
async def test_a_box_outside_the_picture_is_not_a_target_and_nothing_is_clicked():
	desktop = FakeDesktop()
	brain = FakeBrain({"found": True, "label": "Play", "box_2d": [1200, 1200, 1300, 1300], "confidence": 0.99})
	outcome = await operator(desktop, brain=brain).operate(77, "play", confirm="never")
	assert not outcome.ok and desktop.clicks() == []


@pytest.mark.asyncio
async def test_without_a_vision_model_nothing_is_guessed():
	class NoVision(FakeBrain):
		def ready(self, role):
			return (False, "no Gemini key")

	desktop, brain = FakeDesktop(), NoVision(SIGHTED)
	outcome = await operator(desktop, brain=brain).operate(77, "play", confirm="never")
	assert not outcome.ok and brain.asked == [] and desktop.clicks() == []
	assert "didn't click anything" in outcome.say


@pytest.mark.asyncio
async def test_a_picture_of_a_covered_window_is_not_trusted_it_is_taken_again_once_the_window_is_in_front():
	desktop = CoveredUntilFocusedTwice()
	outcome = await operator(desktop, brain=FakeBrain(SIGHTED)).operate(77, "play", confirm="never")
	assert outcome.ok and outcome.how == "sight"
	pictures = [args for name, args in desktop.calls if name == "screen.grab" and args.get("picture", True)]
	assert len(pictures) == 2 and desktop.focused == 2  # the covered one was thrown away, not shown to the model


@pytest.mark.asyncio
async def test_text_that_ocr_places_outside_the_window_is_not_clicked():
	desktop = FakeDesktop()
	desktop.lines = [{"text": "Save", "x": 5000, "y": 5000, "w": 80, "h": 20}]  # nowhere near the window at (100, 50) 1600x900
	outcome = await operator(desktop).operate(77, "save", sight=False)
	assert not outcome.ok and desktop.clicks() == []


@pytest.mark.asyncio
async def test_a_window_that_closes_after_the_click_counts_as_something_happening():
	desktop = ClosesWhenClicked()
	desktop.lines = [{"text": "Close", "x": 300, "y": 200, "w": 80, "h": 20}]
	outcome = await operator(desktop).operate(77, "close")
	assert outcome.ok and outcome.changed and len(desktop.clicks()) == 1  # and it was not clicked again


@pytest.mark.asyncio
async def test_failing_to_bring_the_window_forward_does_not_stop_the_attempt():
	desktop = FocusFails()
	desktop.lines = [{"text": "Next", "x": 1000, "y": 700, "w": 60, "h": 30}]
	assert (await operator(desktop).operate(77, "next")).ok


@pytest.mark.asyncio
async def test_hovering_does_not_claim_a_change_and_an_unknown_action_does_nothing():
	desktop = FakeDesktop()
	desktop.lines = [{"text": "Track", "x": 300, "y": 200, "w": 100, "h": 20}]
	hover = await operator(desktop).operate(77, "track", "hover")
	assert hover.ok and hover.acted and not hover.changed
	desktop.calls.clear()
	outcome = await operator(desktop).operate(77, "track", "format_disk")
	assert not outcome.ok and desktop.calls == []  # not even a look at the window


# ---------------------------------------------------------------------------------------------- privacy


@pytest.mark.asyncio
async def test_a_screenshot_never_reaches_the_event_stream_or_the_log(caplog):
	"""A window can show anything: its picture goes to the vision model that was asked, and nowhere else."""
	import asyncio
	import logging

	from yuna_agent.desktop import DesktopBridge
	from yuna_agent.events import EventBus

	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("2.2.0", ["screen.grab"])
	secret = "PRIVATE-PIXELS-" + base64.b64encode(b"bank balance 1,234.56").decode()
	seen = []
	bus.taps.append(lambda event: seen.append(str(event.payload)))

	async def shell():  # the Windows app: reads the request, answers with a picture
		while not seen:
			await asyncio.sleep(0.01)
		bridge.resolve(next(iter(bridge._pending)), True, {"hwnd": 1, "picture": secret}, None)

	with caplog.at_level(logging.DEBUG):
		answer = asyncio.create_task(shell())
		result = await bridge.call("screen.grab", hwnd=1, picture=True)
		await answer
	assert result["picture"] == secret  # the caller gets it
	assert not any("PRIVATE-PIXELS" in text for text in seen)  # no event carried it
	assert not any("PRIVATE-PIXELS" in record.getMessage() for record in caplog.records)  # nor a log line
	assert not any("PRIVATE-PIXELS" in str(event.payload) for event in bus._history)  # nor the replayed history
