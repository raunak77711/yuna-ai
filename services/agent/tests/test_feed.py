"""'Keep scrolling' only ever moves, only in the feed she was asked to scroll, and Stop, a new request or leaving the feed
ends it. These are the rules that decide that, without a browser."""

import asyncio
from types import SimpleNamespace

import pytest

from yuna_agent.contracts import TaskStatus
from yuna_agent.feed import FASTEST, SLOWEST, FeedSkill, same_feed


@pytest.mark.parametrize(
	("start", "now", "same"),
	[
		("https://www.youtube.com/shorts/abc", "https://www.youtube.com/shorts/def", True),  # the next short is still the shorts feed
		("https://www.youtube.com/shorts/abc", "https://www.youtube.com/watch?v=xyz", False),  # a different part of the site
		("https://www.youtube.com/shorts/abc", "https://m.youtube.com/shorts/abc", False),  # a different host is a different site
		("https://www.tiktok.com/foryou", "https://www.tiktok.com/@someone/video/123", True),  # the for-you page becomes /@x/video/…
		("https://www.tiktok.com/", "https://www.tiktok.com/@someone/video/123", True),
		("https://www.instagram.com/reels/a/", "https://www.instagram.com/reels/b/", True),
		("https://www.instagram.com/reels/a/", "https://www.instagram.com/direct/inbox/", False),
		("https://news.example/", "https://news.example/story/1", True),  # a site root: every page of it
		("https://a.example/feed", "http://a.example/feed", False),  # a downgrade to http is not the same page
		("https://a.example/feed", "https://evil.example/feed", False),
		("https://a.example/feed", "", False),
	],
)
def test_the_feed_is_the_same_only_on_the_same_site_and_section(start, now, same):
	assert same_feed(start, now) is same


def scrolling(interval=10.0):
	"""A skill that is mid-scroll over a page task nothing has ended."""
	ended = []
	record = SimpleNamespace(status=TaskStatus.running, target_id="t1")
	controller = SimpleNamespace(page_task=record, end_page_task=lambda: ended.append(True))
	skill = FeedSkill(SimpleNamespace(controller=controller, browse=SimpleNamespace(), say=lambda *a, **k: None))
	skill._record, skill.interval = record, interval
	skill._loop = asyncio.create_task(asyncio.sleep(60))
	return skill, record, ended


async def test_faster_and_slower_stay_within_the_limits_and_resume_scrolling():
	skill, _, _ = scrolling(10.0)
	skill.paused = True
	assert (await skill.control("faster"))["say"] == "Faster: every 6 seconds." and skill.paused is False
	for _ in range(5):
		await skill.control("faster")
	assert skill.interval == FASTEST
	for _ in range(8):
		await skill.control("slower")
	assert skill.interval == SLOWEST
	skill.halt()


async def test_pause_and_resume_do_not_end_the_task():
	skill, _, ended = scrolling()
	assert (await skill.control("pause"))["say"] == "Paused." and skill.paused is True
	assert (await skill.control("resume"))["say"] == "Scrolling again." and skill.paused is False
	assert ended == []
	skill.halt()


async def test_stop_ends_the_loop_and_the_page_task_and_she_says_so_once():
	skill, _, ended = scrolling()
	assert (await skill.control("stop"))["say"] == "Stopped scrolling."
	assert ended == [True] and not skill.running and skill._record is None


async def test_when_the_page_task_was_replaced_the_loop_is_no_longer_hers():
	skill, record, _ = scrolling()
	assert skill.running
	skill.a.controller.page_task = SimpleNamespace(status=TaskStatus.running)  # a different request took over
	assert not skill.running
	record.status = TaskStatus.cancelled
	skill.halt()


async def test_a_finished_page_task_is_not_running_either():
	skill, record, _ = scrolling()
	record.status = TaskStatus.completed
	assert not skill.running
	skill.halt()


async def test_commands_when_nothing_is_scrolling_are_answered_honestly():
	skill = FeedSkill(SimpleNamespace(controller=SimpleNamespace(page_task=None), browse=SimpleNamespace()))
	for action in ("pause", "faster", "stop"):
		result = await skill.control(action)
		assert not result["ok"] and "Say keep scrolling to start" in result["say"]
