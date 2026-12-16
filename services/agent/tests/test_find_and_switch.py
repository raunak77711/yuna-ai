"""Finding a file, opening what was found, and bringing a window forward: what is sent to Windows, and what she says
about what actually happened."""

import pytest

from test_assistant import make, spoken

REPORT = {"name": "Report.pdf", "path": "C:\\Users\\me\\Documents\\Report.pdf", "modified": "2026-11-02T10:00:00"}
OLDER = {"name": "Report old.pdf", "path": "C:\\Users\\me\\Documents\\Report old.pdf", "modified": "2026-05-01T09:00:00"}
PROJECT = {"name": "yuna-ai", "path": "C:\\Users\\me\\code\\yuna-ai", "modified": "2026-12-01T09:00:00"}


async def test_finding_a_kind_of_file_asks_windows_for_exactly_those_extensions(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"files.find": {"result": {"files": [REPORT, OLDER]}}})
	result = await assistant.run_tool("find_files", {"query": "report", "kind": "pdf"})
	assert shell.requests == [("files.find", {"query": "report", "extensions": ["pdf"], "limit": 6, "folders": False})]
	assert result["ok"] and [f["name"] for f in result["files"]] == ["Report.pdf", "Report old.pdf"]
	assert spoken(said) == ["The newest is Report.pdf, from 2026-11-02. I found 2 in all. Say open it to open it."]
	assert assistant.context.last_files == [REPORT, OLDER] and assistant.context.last_list == "files"


async def test_looking_for_projects_asks_for_folders(tmp_path):
	assistant, shell, _, _ = make(tmp_path, {"files.find": {"result": {"files": [PROJECT]}}})
	await assistant.run_tool("find_files", {"query": "yuna", "folders": True})
	assert shell.requests[0][1]["folders"] is True and shell.requests[0][1]["extensions"] == []


async def test_nothing_found_is_said_plainly_and_leaves_nothing_to_open(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"files.find": {"result": {"files": []}}})
	result = await assistant.run_tool("find_files", {"query": "tax", "kind": "pdf"})
	assert result["ok"] and result["files"] == []
	assert spoken(said) == ["I didn't find any pdf matching tax in your folders."]
	opened = await assistant.run_tool("open_found", {"number": 1})
	assert not opened["ok"] and [cmd for cmd, _ in shell.requests] == ["files.find"]  # nothing was opened


async def test_open_it_opens_the_numbered_result_and_only_that_one(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"files.find": {"result": {"files": [REPORT, OLDER]}}, "open.path": {"result": {"kind": "file"}}})
	await assistant.run_tool("find_files", {"query": "report"})
	result = await assistant.run_tool("open_found", {"number": 2})
	assert result["ok"] and shell.requests[-1] == ("open.path", {"path": OLDER["path"]})
	assert [cmd for cmd, _ in shell.requests].count("open.path") == 1 and "Opened Report old.pdf." in spoken(said)


@pytest.mark.parametrize("number", [0, 3, -1])
async def test_a_number_outside_the_results_opens_nothing(tmp_path, number):
	assistant, shell, _, _ = make(tmp_path, {"files.find": {"result": {"files": [REPORT, OLDER]}}})
	await assistant.run_tool("find_files", {"query": "report"})
	result = await assistant.run_tool("open_found", {"number": number})
	assert not result["ok"] and "open.path" not in [cmd for cmd, _ in shell.requests]


async def test_a_project_can_be_opened_in_vs_code_by_a_path_it_was_found_at(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"files.find": {"result": {"files": [PROJECT]}}})
	await assistant.run_tool("find_files", {"query": "yuna", "folders": True})
	await assistant.run_tool("open_found", {"number": 1, "with_app": "vscode"})
	assert shell.requests[-1] == ("open.uri", {"uri": "vscode://file/C:/Users/me/code/yuna-ai"})
	assert "Opened yuna-ai in VS Code." in spoken(said)


# ---------------------------------------------------------------------------------------------- windows

CHROME = {"hwnd": 11, "title": "Inbox - Gmail - Google Chrome", "process": "chrome"}
CODE = {"hwnd": 12, "title": "agent.py - yuna-ai - Visual Studio Code", "process": "Code"}


async def test_a_named_window_is_found_and_focused_by_its_handle(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"windows.list": {"result": {"windows": [CODE, CHROME]}}, "windows.focus": {"result": {"focused": True, "window": CHROME}}})
	result = await assistant.run_tool("switch_window", {"target": "chrome"})
	assert result["ok"] and shell.requests[-1] == ("windows.focus", {"hwnd": 11})
	assert spoken(said) == ["Switched to Google Chrome."]


async def test_a_spoken_alias_finds_the_window_with_the_longer_name(tmp_path):
	assistant, shell, _, _ = make(tmp_path, {"windows.list": {"result": {"windows": [CHROME, CODE]}}, "windows.focus": {"result": {"focused": True, "window": CODE}}})
	result = await assistant.run_tool("switch_window", {"target": "vs code"})
	assert result["ok"] and shell.requests[-1] == ("windows.focus", {"hwnd": 12})


async def test_no_such_window_is_said_and_nothing_is_focused(tmp_path):
	assistant, shell, _, said = make(tmp_path, {"windows.list": {"result": {"windows": [CHROME]}}})
	result = await assistant.run_tool("switch_window", {"target": "photoshop"})
	assert not result["ok"] and "windows.focus" not in [cmd for cmd, _ in shell.requests]
	assert spoken(said) == ["I don't see a window for photoshop."]


async def test_a_switch_windows_refuses_is_not_claimed(tmp_path):
	assistant, _, _, said = make(tmp_path, {"windows.list": {"result": {"windows": [CHROME]}}, "windows.focus": {"result": {"focused": False, "window": CHROME}}})
	result = await assistant.run_tool("switch_window", {"target": "chrome"})
	assert not result["ok"] and spoken(said) == ["Windows didn't let me switch just then."]


async def test_the_previous_window_uses_windows_own_order(tmp_path):
	assistant, shell, _, _ = make(tmp_path, {"windows.previous": {"result": {"focused": True, "window": CODE}}})
	result = await assistant.run_tool("switch_window", {"target": "previous"})
	assert result["ok"] and [cmd for cmd, _ in shell.requests] == ["windows.previous"]
