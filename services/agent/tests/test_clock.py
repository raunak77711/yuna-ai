"""'What time is it?' is answered from this computer's clock, in the owner's time zone, with no model and no network."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from yuna_agent.assistant import route_locally
from test_assistant import make, spoken  # noqa: F401 - helpers

KATHMANDU = ZoneInfo("Asia/Kathmandu")


@pytest.mark.parametrize(
	("said", "what"),
	[
		("what time is it", "time"),
		("What's the time?", "time"),
		("what is the current time", "time"),
		("what time is it right now", "time"),
		("tell me the time", "time"),
		("hey Yuna, what time is it", "time"),
		("अहिले कति बज्यो", "time"),
		("ahile kati bajyo", "time"),
		("what's the date", "date"),
		("what is today's date", "date"),
		("what's the date today", "date"),
		("what day is it", "day"),
		("what day is it today", "day"),
		("what's today", "day"),
		("आज कुन दिन हो", "day"),
	],
)
def test_clock_questions_route_without_a_model(said, what):
	assert route_locally(said) == ("get_time", {"what": what})


@pytest.mark.parametrize("said", ["what time is the meeting", "what time does the store open", "what time is it in tokyo", "what's the date of the exam", "what day is the party"])
def test_questions_about_other_times_are_not_the_clock(said):
	routed = route_locally(said)
	assert routed is None or routed[0] != "get_time", routed


@pytest.mark.parametrize(
	("moment", "what", "say"),
	[
		(datetime(2026, 12, 16, 15, 42, tzinfo=KATHMANDU), "time", "It's 3:42 PM."),
		(datetime(2026, 12, 16, 0, 5, tzinfo=KATHMANDU), "time", "It's 12:05 AM."),
		(datetime(2026, 12, 16, 12, 0, tzinfo=KATHMANDU), "time", "It's 12:00 PM."),
		(datetime(2026, 12, 16, 9, 7, tzinfo=KATHMANDU), "date", "Today is Wednesday, December 16."),
		(datetime(2026, 12, 6, 9, 7, tzinfo=KATHMANDU), "day", "It's Sunday."),
		(datetime(2026, 12, 6, 21, 30, tzinfo=KATHMANDU), "", "It's 9:30 PM on Sunday, December 6."),
	],
)
async def test_the_clock_is_read_aloud_plainly(tmp_path, moment, what, say):
	assistant, _, _, said = make(tmp_path, {})
	assistant.clock = lambda: moment
	result = await assistant.run_tool("get_time", {"what": what} if what else {})
	assert result["ok"] and spoken(said) == [say]


async def test_the_clock_uses_the_owners_time_zone_not_utc(tmp_path):
	assistant, _, _, _ = make(tmp_path, {})
	assert assistant.timezone == "Asia/Kathmandu"
	assert assistant.clock().utcoffset().total_seconds() == 5 * 3600 + 45 * 60
