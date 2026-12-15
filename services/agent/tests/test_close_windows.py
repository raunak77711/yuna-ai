"""Closing windows is the owner's call. She closes only what was named, asks before closing everything, never forces past
an app's own 'save changes?' question, and only answers it with words that mean that."""

import time

from yuna_agent.windows import WindowSkill

NOTEPAD = {"hwnd": 1, "title": "notes.txt - Notepad", "process": "notepad"}
EXCEL = {"hwnd": 2, "title": "Budget 2027 - Excel", "process": "EXCEL"}
CHROME = {"hwnd": 3, "title": "Inbox - Gmail - Google Chrome", "process": "chrome"}
SAVE_BOX = {"text": "Do you want to save changes to notes.txt?", "buttons": [{"name": "Save", "ref": "b.save"}, {"name": "Don't save", "ref": "b.dont"}, {"name": "Cancel", "ref": "b.cancel"}]}


class Bridge:
	"""The desktop bridge as the skill sees it: the open windows, which is in front, and what closing each one does."""

	def __init__(self, windows, foreground=1, answers=None):
		self.windows, self.foreground, self.answers, self.calls, self.gone = windows, foreground, answers or {}, [], set()

	def recent_windows(self):
		return [w for w in self.windows if w["hwnd"] not in self.gone]

	def current_window(self):
		return next((w for w in self.recent_windows() if w["hwnd"] == self.foreground), None)

	def update_windows(self, windows, foreground):
		pass

	async def call(self, cmd, timeout=12, **args):
		self.calls.append((cmd, args))
		if cmd == "windows.close":
			answer = self.answers.get(args["hwnd"], {"closed": True})
			if answer.get("closed"):
				self.gone.add(args["hwnd"])
			return answer
		if cmd == "windows.list":
			return {"windows": self.recent_windows()}
		if cmd == "ui.act":
			self.gone.add(1)  # pressing Save / Don't save lets Notepad finish closing
		return {}

	def closed(self):
		return [args["hwnd"] for cmd, args in self.calls if cmd == "windows.close"]


class Confirmations:
	def __init__(self, yes):
		self.yes, self.asked = yes, []

	async def ask(self, kind, question, details):
		self.asked.append((kind, question, details))
		return self.yes


class Assistant:
	def __init__(self, bridge, yes=True):
		self.desktop, self.confirmations, self.spoken = bridge, Confirmations(yes), []

	def say(self, text, kind="result", private=False):
		self.spoken.append(text)


def skill(windows=(NOTEPAD, EXCEL, CHROME), foreground=1, answers=None, yes=True):
	bridge = Bridge(list(windows), foreground, answers)
	assistant = Assistant(bridge, yes)
	return WindowSkill(assistant), bridge, assistant


# ---------------------------------------------------------------------------------------------- which window


async def test_the_words_for_a_window_find_the_right_one():
	window, *_ = skill()
	for said, expected in (("this", NOTEPAD), ("it", NOTEPAD), ("the other one", EXCEL), ("excel", EXCEL), ("the budget", EXCEL), ("browser", CHROME), ("my browser", CHROME), ("google chrome", CHROME), ("gmail", CHROME), ("notepad window", NOTEPAD)):
		assert await window.find(said) == expected, said
	assert await window.find("photoshop") is None


async def test_closing_one_window_closes_only_that_one_and_says_which():
	window, bridge, _ = skill()
	result = await window.close_window("excel")
	assert result["ok"] and result["say"] == "Closed Budget 2027 - Excel." and bridge.closed() == [2]


async def test_closing_a_window_that_is_not_open_closes_nothing():
	window, bridge, _ = skill()
	result = await window.close_window("photoshop")
	assert not result["ok"] and "I don't see photoshop open" in result["say"] and bridge.closed() == []


# ---------------------------------------------------------------------------------------------- unsaved work


async def test_an_app_asking_about_unsaved_work_is_never_forced_shut():
	window, bridge, _ = skill(answers={1: {"closed": False, "question": SAVE_BOX}})
	result = await window.close_window("this")
	assert not result["ok"] and "Do you want to save changes to notes.txt" in result["say"] and "save" in result["say"].lower()
	assert bridge.closed() == [1] and not [c for c in bridge.calls if c[0] == "ui.act"]  # asked once; nothing pressed on the owner's behalf
	assert window.question is not None


async def test_dont_save_only_when_the_owner_says_so_and_then_it_closes():
	window, bridge, assistant = skill(answers={1: {"closed": False, "question": SAVE_BOX}})
	await window.close_window("this")
	assert await window.answer("don't save") is True
	assert [a["ref"] for cmd, a in bridge.calls if cmd == "ui.act"] == ["b.dont"]
	assert assistant.spoken[-1] == "Closed without saving notes.txt - Notepad."


async def test_cancel_leaves_the_window_open_and_presses_cancel():
	window, bridge, assistant = skill(answers={1: {"closed": False, "question": SAVE_BOX}})
	await window.close_window("this")
	assert await window.answer("never mind") is True
	assert [a["ref"] for cmd, a in bridge.calls if cmd == "ui.act"] == ["b.cancel"] and assistant.spoken[-1] == "Okay, it's still open."


async def test_words_about_something_else_do_not_answer_the_question():
	window, bridge, _ = skill(answers={1: {"closed": False, "question": SAVE_BOX}})
	await window.close_window("this")
	for words in ("open spotify", "what time is it", "maybe", "closed", "yes please open chrome"):
		assert await window.answer(words) is False, words
	assert not [c for c in bridge.calls if c[0] == "ui.act"] and window.question is not None


async def test_an_old_question_is_not_answered_by_a_stray_yes():
	window, bridge, _ = skill(answers={1: {"closed": False, "question": SAVE_BOX}})
	await window.close_window("this")
	window.question["at"] = time.monotonic() - 500  # long forgotten
	assert await window.answer("yes") is False
	assert window.question is None and not [c for c in bridge.calls if c[0] == "ui.act"]


# ---------------------------------------------------------------------------------------------- everything


async def test_close_everything_asks_first_and_a_no_closes_nothing():
	window, bridge, assistant = skill(yes=False)
	result = await window.close_window("all")
	assert not result["ok"] and result["refused"] and bridge.closed() == []
	kind, question, details = assistant.confirmations.asked[0]
	assert kind == "close_all" and "3 windows" in question and "Notepad" in details[0][1] and "Excel" in details[0][1]


async def test_close_everything_with_no_way_to_ask_closes_nothing():
	window, bridge, assistant = skill()
	assistant.confirmations = None
	assert not (await window.close_window("everything"))["ok"] and bridge.closed() == []


async def test_close_everything_after_a_yes_closes_each_window():
	window, bridge, _ = skill(yes=True)
	result = await window.close_window("all my windows")
	assert result["ok"] and result["say"] == "Closed all 3." and sorted(bridge.closed()) == [1, 2, 3]


async def test_close_everything_stops_at_the_first_window_with_unsaved_work_and_says_how_far_it_got():
	window, bridge, _ = skill(windows=(EXCEL, NOTEPAD, CHROME), answers={1: {"closed": False, "question": SAVE_BOX}})
	result = await window.close_window("all")
	assert not result["ok"] and result["say"].startswith("I closed 1. ")
	assert bridge.closed() == [2, 1]  # Excel closed; Notepad asked; Chrome was never touched
	assert window.question["closing"] == NOTEPAD


async def test_close_everything_with_nothing_open_says_so():
	window, bridge, _ = skill(windows=())
	assert (await window.close_window("all"))["say"] == "Nothing is open." and bridge.closed() == []
