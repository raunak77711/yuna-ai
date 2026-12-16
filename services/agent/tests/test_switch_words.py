"""'Switch to Chrome' and friends: a spoken app name brings that window forward, without a model. Browser tabs, settings
and websites that merely start with the same words are not windows."""

import pytest

from yuna_agent.assistant import route_locally


@pytest.mark.parametrize(
	("said", "target"),
	[
		("switch to chrome", "chrome"),
		("Switch to Spotify", "spotify"),
		("switch to the file explorer", "file explorer"),
		("switch to notepad window", "notepad"),
		("bring up chrome", "chrome"),
		("bring chrome to the front", "chrome"),
		("bring the calculator forward", "calculator"),
		("focus word", "word"),
		("jump to excel", "excel"),
		("show me spotify", "spotify"),
		("alt tab", "previous"),
		("alt-tab", "previous"),
		("switch windows", "previous"),
		("next window", "previous"),
		("switch apps", "previous"),
	],
)
def test_naming_a_window_brings_it_forward(said, target):
	assert route_locally(said) == ("switch_window", {"target": target})


@pytest.mark.parametrize(
	("said", "routed"),
	[
		("switch to tab 2", "switch_tab"),
		("switch to the pricing tab", "switch_tab"),
		("switch to the previous app", "switch_window"),
		("go back to the last window", "switch_window"),
		("focus on the email field", "focus"),  # a form field on the page, not a window
	],
)
def test_tabs_and_the_previous_window_keep_their_own_routes(said, routed):
	assert route_locally(said)[0] == routed


@pytest.mark.parametrize("said", ["switch to dark mode", "switch to my other account", "switch to full screen", "switch to the next slide", "show me it", "focus on this", "switch to 2", "switch to chrome and open youtube"])
def test_things_that_are_not_windows_are_not_switched_to(said):
	routed = route_locally(said)
	assert routed is None or routed[0] != "switch_window", routed
