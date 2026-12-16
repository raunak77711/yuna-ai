"""Which browser websites open in (the owner's own, the Yuna browser, or one they name), what she says when the browser
did or did not show a window, and how she lists what is open."""

import pytest

from test_assistant import make, spoken

INSTALLED = [{"id": "chrome", "name": "Google Chrome"}, {"id": "firefox", "name": "Mozilla Firefox"}, {"id": "msedge", "name": "Microsoft Edge"}]
INFO = {"result": {"default": {"id": "msedge", "name": "Microsoft Edge"}, "installed": INSTALLED}}
WINDOW = {"hwnd": 77, "title": "Example - Mozilla Firefox", "process": "firefox"}


def browser_answers(**opened):
	return {"browsers.info": INFO, "browsers.open": {"result": {"browser": {"name": "Mozilla Firefox"}, "window": WINDOW, "visible": True, "foreground": True, **opened}}}


@pytest.mark.parametrize(("said", "stored", "reply"), [
	("default", "own", "Websites will open in Microsoft Edge."),
	("my default browser", "own", "Websites will open in Microsoft Edge."),
	("the yuna browser", "yuna", "Websites will open in the separate Yuna browser."),
	("firefox", "firefox", "Websites will open in Mozilla Firefox."),
	("the chrome browser", "chrome", "Websites will open in Google Chrome."),
	("edge", "msedge", "Websites will open in Microsoft Edge."),
])
async def test_choosing_a_browser_stores_that_choice_and_says_so(tmp_path, said, stored, reply):
	assistant, _, _, _ = make(tmp_path, browser_answers())
	result = await assistant.windows.set_browser(said)
	assert result == {"ok": True, "say": reply}
	assert assistant.windows.preference() == stored


async def test_a_browser_that_is_not_installed_changes_nothing(tmp_path):
	assistant, _, _, _ = make(tmp_path, browser_answers())
	result = await assistant.windows.set_browser("opera")
	assert not result["ok"] and "opera isn't installed" in result["say"] and "Google Chrome, Mozilla Firefox, Microsoft Edge" in result["say"]
	assert assistant.windows.preference() == "own"


async def test_the_owners_own_browser_is_the_default_so_no_browser_is_named(tmp_path):
	assistant, shell, _, _ = make(tmp_path, browser_answers())
	await assistant.windows.open_in_browser("https://example.com/a")
	cmd, args = shell.requests[-1]
	assert cmd == "browsers.open" and "which" not in args and args["background"] is False


async def test_a_chosen_browser_is_the_one_asked_for_and_a_named_one_wins_once(tmp_path):
	assistant, shell, _, _ = make(tmp_path, browser_answers())
	await assistant.windows.set_browser("firefox")
	await assistant.windows.open_in_browser("https://example.com/a")
	assert shell.requests[-1][1]["which"] == "firefox"
	await assistant.windows.open_in_browser("https://example.com/a", which="chrome")
	assert shell.requests[-1][1]["which"] == "chrome" and assistant.windows.preference() == "firefox"


async def test_a_page_in_the_owners_browser_is_reported_as_opened_only_when_a_window_is_there(tmp_path):
	assistant, _, _, _ = make(tmp_path, browser_answers())
	result = await assistant.windows.open_in_browser("https://www.example.com/a")
	assert result["ok"] and result["say"] == "Opened example.com in Mozilla Firefox."
	assert assistant.desktop.window(77) == WINDOW  # she now knows which window it is

	assistant, _, _, _ = make(tmp_path, browser_answers(visible=False))
	result = await assistant.windows.open_in_browser("https://www.example.com/a")
	assert not result["ok"] and "I don't see its window yet" in result["say"]

	assistant, _, _, _ = make(tmp_path, browser_answers(foreground=False))
	result = await assistant.windows.open_in_browser("https://www.example.com/a")
	assert result["ok"] and "kept it behind another window" in result["say"]


async def test_opening_in_the_background_does_not_take_the_front(tmp_path):
	assistant, shell, _, _ = make(tmp_path, browser_answers())
	result = await assistant.windows.open_in_browser("https://www.example.com/a", background=True)
	assert result["ok"] and result["say"] == "Opened example.com in Mozilla Firefox, in the background."
	assert shell.requests[-1][1]["background"] is True and assistant.desktop.window(77) is None


async def test_opening_a_page_resets_what_this_page_means(tmp_path):
	assistant, _, _, _ = make(tmp_path, browser_answers())
	assistant.browse.tab = "an-old-tab"
	await assistant.windows.open_in_browser("https://www.example.com/a")
	assert assistant.browse.tab is None


# ---------------------------------------------------------------------------------------------- what is open

async def test_nothing_open_is_said_plainly(tmp_path):
	assistant, _, _, _ = make(tmp_path, {"windows.list": {"result": {"windows": [], "foreground": 0}}})
	assert (await assistant.windows.list_windows())["say"] == "Nothing is open."


async def test_the_open_windows_are_listed_starting_with_where_she_is(tmp_path):
	windows = [
		{"hwnd": 1, "title": "agent.py - yuna-ai - Visual Studio Code", "process": "Code", "minimized": False},
		{"hwnd": 2, "title": "Inbox - Gmail - Google Chrome", "process": "chrome", "minimized": False},
	]
	assistant, _, _, _ = make(tmp_path, {"windows.list": {"result": {"windows": windows, "foreground": 1}}})
	result = await assistant.windows.list_windows()
	assert result["say"] == "You're in agent.py, Visual Studio Code. Also open: Inbox, Google Chrome." and result["private"] is True


async def test_a_single_window_is_not_listed_twice(tmp_path):
	windows = [{"hwnd": 1, "title": "Notepad", "process": "notepad", "minimized": False}]
	assistant, _, _, _ = make(tmp_path, {"windows.list": {"result": {"windows": windows, "foreground": 1}}})
	assert (await assistant.windows.list_windows())["say"] == "You're in Notepad. Nothing else is open."
