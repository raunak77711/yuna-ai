"""docs/offline-commands.md promises what she understands instantly. Every phrase in its table must still route to the tool
the table names, and every tool it names must exist, so the page cannot go out of date."""

import re
from pathlib import Path

import pytest

from yuna_agent.assistant import route_locally
from test_assistant import make

DOC = Path(__file__).resolve().parents[3] / "docs" / "offline-commands.md"
ROW = re.compile(r"^\| `(?P<say>[^`]+)` \| `(?P<tool>[a-z_]+)` \|", re.M)
ROWS = ROW.findall(DOC.read_text(encoding="utf-8"))


def test_the_page_lists_a_real_set_of_commands():
	assert len(ROWS) >= 20


@pytest.mark.parametrize(("said", "tool"), ROWS)
def test_each_documented_phrase_still_routes_to_the_tool_it_names(said, tool):
	routed = route_locally(said)
	assert routed is not None and routed[0] == tool, (said, routed)


async def test_every_tool_the_page_names_exists(tmp_path):
	assistant, *_ = make(tmp_path, {})
	assert [tool for _, tool in ROWS if tool not in assistant.tools] == []
