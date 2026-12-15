"""Phase 8: file and system actions. Each change shows the exact path and needs a yes; recycling a folder with things in
it needs a second yes; protected places are refused before anything is asked; results are checked before Yuna says
done. Recycling goes to the Recycle Bin; there is no permanent delete."""

from __future__ import annotations

import pytest

from test_assistant import KEY, FakeShell
from yuna_agent.assistant import Assistant, route_locally
from yuna_agent.desktop import COMMANDS, DesktopBridge
from yuna_agent.events import EventBus
from yuna_agent.files import protected_reason
from yuna_agent.store import Store

REPORT = "C:\\Users\\me\\Downloads\\report.pdf"
PROJECT = "C:\\Users\\me\\Documents\\old-project"


@pytest.mark.parametrize(
	"path",
	["C:\\Windows\\System32\\x.dll", "c:\\program files\\app", "C:\\ProgramData\\a", "C:\\Users\\me\\AppData\\Roaming\\Yuna", "C:\\", "C:\\Users\\me", "C:\\Users\\me\\.ssh\\id_rsa", "\\\\server\\share", "report.pdf", "C:\\Users\\me\\Documents\\..\\..\\..\\Windows\\a", "C:\\$Recycle.Bin\\x"],
)
def test_protected_places_are_refused_in_the_agent_too(path):
	assert protected_reason(path)


def test_ordinary_files_are_not_protected():
	assert protected_reason(REPORT) is None and protected_reason("D:\\Photos\\2026") is None


def test_there_is_no_permanent_delete_command():
	assert not {c for c in COMMANDS if "delete" in c or "remove" in c or "shell" in c}


@pytest.mark.parametrize(
	("said", "tool", "args"),
	[
		("move it to documents", "move_file", {"number": 1, "to_folder": "documents"}),
		("move the second one to my desktop", "move_file", {"number": 2, "to_folder": "desktop"}),
		("create a folder called invoices on my desktop", "create_folder", {"name": "invoices", "in_folder": "desktop"}),
		("make a new folder named Tax 2026 in documents", "create_folder", {"name": "tax 2026", "in_folder": "documents"}),
		("delete it", "recycle_file", {"number": 1}),
		("delete the third one", "recycle_file", {"number": 3}),
		("move that file to the recycle bin", "recycle_file", {"number": 1}),
		("read my clipboard", "read_clipboard", {}),
		("what's on my clipboard", "read_clipboard", {}),
		("minimize this window", "window_state", {"state": "minimize"}),
		("maximise it", "window_state", {"state": "maximize"}),
		("restore the window", "window_state", {"state": "restore"}),
	],
)
def test_file_and_window_phrases(said, tool, args):
	assert route_locally(said) == (tool, args)


class Answers:
	def __init__(self, *answers):
		self.answers = list(answers)
		self.asked: list[tuple[str, list, bool]] = []

	async def ask(self, kind, title, details, danger=False):
		self.asked.append((title, details, danger))
		return self.answers.pop(0) if self.answers else False


def make(tmp_path, answers, *yes, found=None):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	assistant = Assistant(bus, controller=None, desktop=bridge, brain=None, store=Store(str(tmp_path), KEY), browser=None)
	assistant.confirmations = Answers(*yes)
	assistant.context.last_files = found if found is not None else [{"name": "report.pdf", "path": REPORT, "kind": "file"}]
	shell = FakeShell(bus, bridge, answers)
	return assistant, shell


def cmds(shell):
	return [c for c, _ in shell.requests]


async def test_move_asks_with_the_exact_paths_then_checks_the_result(tmp_path):
	answers = {
		"files.move": {"result": {"moved": True, "from": REPORT, "to": "C:\\Users\\me\\Documents\\report.pdf"}},
		"files.info": lambda args: {"result": {"exists": args["path"].endswith("Documents\\report.pdf"), "path": args["path"], "kind": "file"}},
	}
	assistant, shell = make(tmp_path, answers, True)
	result = await assistant.run_tool("move_file", {"number": 1, "to_folder": "documents"})
	assert result["ok"] and "Documents" in result["say"]
	title, details, _ = assistant.confirmations.asked[0]
	assert ("From", REPORT) in details and ("To", "Documents") in details
	assert cmds(shell) == ["files.move", "files.info", "files.info"]  # moved, then: the new place has it, the old doesn't


async def test_no_means_nothing_moves(tmp_path):
	assistant, shell = make(tmp_path, {}, False)
	result = await assistant.run_tool("move_file", {"number": 1, "to_folder": "documents"})
	assert result["ok"] is False and cmds(shell) == []


async def test_a_move_that_did_not_happen_is_not_called_done(tmp_path):
	answers = {"files.move": {"result": {"moved": True, "from": REPORT, "to": "C:\\Users\\me\\Documents\\report.pdf"}}, "files.info": {"result": {"exists": True}}}
	assistant, _ = make(tmp_path, answers, True)
	result = await assistant.run_tool("move_file", {"number": 1, "to_folder": "documents"})
	assert result["ok"] is False and "check" in result["say"].lower()


async def test_protected_source_is_refused_before_asking(tmp_path):
	assistant, shell = make(tmp_path, {}, True, found=[{"name": "hosts", "path": "C:\\Windows\\System32\\drivers\\etc\\hosts", "kind": "file"}])
	result = await assistant.run_tool("recycle_file", {"number": 1})
	assert result["ok"] is False and "protected" in result["say"] and assistant.confirmations.asked == [] and cmds(shell) == []


async def test_recycling_a_file_needs_one_yes_and_is_checked(tmp_path):
	gone = {"n": 0}

	def info(args):
		gone["n"] += 1
		return {"result": {"exists": gone["n"] == 1, "kind": "file", "path": args["path"], "name": "report.pdf"}}

	assistant, shell = make(tmp_path, {"files.info": info, "files.recycle": {"result": {"recycled": REPORT}}}, True)
	result = await assistant.run_tool("recycle_file", {"number": 1})
	assert result["ok"] and "Recycle Bin" in result["say"]
	assert len(assistant.confirmations.asked) == 1 and assistant.confirmations.asked[0][2] is True  # shown as dangerous
	assert ("Path", REPORT) in assistant.confirmations.asked[0][1]
	assert shell.requests[1] == ("files.recycle", {"path": REPORT, "recursive": False})


async def test_a_folder_with_things_in_it_needs_a_second_yes(tmp_path):
	folder = [{"name": "old-project", "path": PROJECT, "kind": "folder"}]
	assistant, shell = make(tmp_path, {"files.info": {"result": {"exists": True, "kind": "folder", "items": 42, "path": PROJECT}}}, True, False, found=folder)
	result = await assistant.run_tool("recycle_file", {"number": 1})
	assert result["ok"] is False and len(assistant.confirmations.asked) == 2
	assert "42" in assistant.confirmations.asked[1][0]
	assert "files.recycle" not in cmds(shell)


async def test_both_yeses_recycle_the_folder_and_its_contents(tmp_path):
	folder = [{"name": "old-project", "path": PROJECT, "kind": "folder"}]
	state = {"n": 0}

	def info(args):
		state["n"] += 1
		return {"result": {"exists": state["n"] == 1, "kind": "folder", "items": 42, "path": PROJECT}}

	assistant, shell = make(tmp_path, {"files.info": info, "files.recycle": {"result": {"recycled": PROJECT}}}, True, True, found=folder)
	result = await assistant.run_tool("recycle_file", {"number": 1})
	assert result["ok"] and ("files.recycle", {"path": PROJECT, "recursive": True}) in shell.requests


async def test_create_folder_is_confirmed_and_checked(tmp_path):
	answers = {"files.create_folder": {"result": {"created": "C:\\Users\\me\\Desktop\\invoices"}}, "files.info": {"result": {"exists": True, "kind": "folder", "items": 0}}}
	assistant, shell = make(tmp_path, answers, True)
	result = await assistant.run_tool("create_folder", {"name": "invoices", "in_folder": "desktop"})
	assert result["ok"] and shell.requests[0] == ("files.create_folder", {"in_folder": "desktop", "name": "invoices"})


async def test_clipboard_is_read_only_after_a_yes(tmp_path):
	assistant, shell = make(tmp_path, {"clipboard.read": {"result": {"text": "meeting at 4", "length": 12}}}, False)
	result = await assistant.run_tool("read_clipboard", {})
	assert result["ok"] is False and cmds(shell) == []
	assistant.confirmations = Answers(True)
	result = await assistant.run_tool("read_clipboard", {})
	assert result["ok"] and "meeting at 4" in result["say"]


async def test_window_state_uses_the_window_the_owner_was_in(tmp_path):
	assistant, shell = make(tmp_path, {"windows.state": {"result": {"state": "minimize"}}})
	assistant.context.foreground = {"hwnd": 4242, "process": "notepad", "title": "notes"}
	result = await assistant.run_tool("window_state", {"state": "minimize"})
	assert result["ok"] and shell.requests[0] == ("windows.state", {"hwnd": 4242, "state": "minimize"})


async def test_file_changes_are_audited_by_level_without_paths(tmp_path):
	gone = {"n": 0}

	def info(args):
		gone["n"] += 1
		return {"result": {"exists": gone["n"] == 1, "kind": "file", "path": args["path"]}}

	assistant, _ = make(tmp_path, {"files.info": info, "files.recycle": {"result": {}}}, True)
	await assistant.run_tool("recycle_file", {"number": 1})
	entry = assistant.store.audit()[0]
	assert entry["tool"] == "recycle_file" and entry["permission"] == "destructive" and entry["summary"] == "number=1" and "report" not in entry["summary"]


async def test_windows_deleting_for_good_is_reported_honestly(tmp_path):
	gone = {"n": 0}

	def info(args):
		gone["n"] += 1
		return {"result": {"exists": gone["n"] == 1, "kind": "file", "path": args["path"]}}

	assistant, _ = make(tmp_path, {"files.info": info, "files.recycle": {"result": {"recycled": REPORT, "in_recycle_bin": False}}}, True)
	result = await assistant.run_tool("recycle_file", {"number": 1})
	assert "permanently" in result["say"] and "You can restore it" not in result["say"]


# ---------------------------------------------------------------------------------------------- finding files by voice


@pytest.mark.parametrize(
	("said", "args"),
	[
		("find my resume", {"query": "resume"}),
		("where is my resume", {"query": "resume"}),
		("where's my tax return", {"query": "tax return"}),
		("find the latest pdf", {"kind": "pdf"}),  # newest first is how find_files already sorts
		("find the invoice pdf", {"query": "invoice", "kind": "pdf"}),
		("find my project folder", {"query": "project", "folders": True}),
		("find a folder called invoices", {"query": "invoices", "folders": True}),
		("find files about invoices", {"query": "invoices"}),
		("look for files named budget", {"query": "budget"}),
		("find the budget spreadsheet", {"query": "budget", "kind": "spreadsheet"}),
		("find my vacation photos", {"query": "vacation", "kind": "photo"}),
		("locate the quarterly slides", {"query": "quarterly", "kind": "slides"}),
	],
)
def test_finding_files_by_voice_routes_without_a_model(said, args):
	assert route_locally(said) == ("find_files", args)


def test_finding_text_on_the_page_stays_on_the_page():
	assert route_locally("find my resume on this page") == ("find_on_page", {"text": "my resume"})
	assert route_locally("find the image on this page") == ("find_on_page", {"text": "the image"})


@pytest.mark.parametrize("said", ["find the login button", "find on page pricing", "find the best pizza near me", "find out what time it is", "where is the nearest atm", "find the weather", "search for cats", "where is my cursor", "where is my mouse", "search for my order status", "find files on this page"])
def test_finding_things_that_are_not_files_is_left_alone(said):
	routed = route_locally(said)
	assert routed is None or routed[0] != "find_files", routed


@pytest.mark.parametrize("said", ["open spotify", "open notepad", "open vs code", "open the downloads folder", "open the browser", "open calculator", "open github.com", "open word"])
def test_opening_an_app_or_a_known_place_still_opens_it(said):
	routed = route_locally(said)
	assert routed is not None and routed[0] != "find_files", routed
