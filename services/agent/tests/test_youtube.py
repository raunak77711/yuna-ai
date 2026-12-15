"""Playing on YouTube: 'playing' is only said when the video's own clock is moving. Over a scripted browser."""

import asyncio

import pytest

from yuna_agent import media
from yuna_agent.media import RESULTS_JS, STATE_JS, YouTube, pick, score

REAL_SLEEP = asyncio.sleep


class FakeBrowser:
	"""The few things media.YouTube asks of a browser: one YouTube tab, search results, and the <video> state over time."""

	def __init__(self, results=None, states=(), consent=False):
		self.results, self.consent, self.states = results or [], consent, list(states)
		self.calls, self.navigated = [], []
		self.cdp = self

	async def page_targets(self):
		return [{"targetId": "tab1", "url": "https://www.youtube.com/"}]

	async def open_url(self, url):
		return "tab1"

	async def _session(self, target_id):
		return "session"

	async def send(self, method, params=None, session_id=None, timeout=None):
		self.calls.append((method, params))
		if method == "Page.navigate":
			self.navigated.append(params["url"])
		return {}

	async def evaluate(self, target_id, expression, timeout=3):
		if expression == RESULTS_JS:
			return {"results": self.results, "consent": self.consent}
		if expression == STATE_JS:
			return self.states.pop(0) if len(self.states) > 1 else (self.states[0] if self.states else {})
		self.calls.append(("evaluate", expression))
		return None


@pytest.fixture(autouse=True)
def quick(monkeypatch):
	async def fast(_seconds):
		await REAL_SLEEP(0)

	monkeypatch.setattr(media.asyncio, "sleep", fast)


VIDEO = {"title": "The Weeknd - Blinding Lights (Official Video)", "channel": "TheWeekndVEVO", "url": "https://www.youtube.com/watch?v=aaa"}
OTHER = {"title": "Blinding Lights (Official Audio) - The Weeknd", "channel": "The Weeknd - Topic", "url": "https://www.youtube.com/watch?v=bbb"}
RUNNING = {"has_video": True, "paused": False, "title": "Blinding Lights", "channel": "The Weeknd", "url": "https://www.youtube.com/watch?v=aaa", "muted": False}


def running(at: float) -> dict:
	return {**RUNNING, "time": at}


async def test_it_says_playing_only_after_the_clock_has_moved():
	browser = FakeBrowser([VIDEO], [running(1.0), running(1.1), running(2.0)])
	result = await YouTube(browser).play("blinding lights by the weeknd")
	assert result["ok"] and result["playing"] and result["choice"] == VIDEO
	assert browser.navigated[-1] == VIDEO["url"]


async def test_a_video_that_opens_but_never_advances_is_not_reported_as_playing():
	browser = FakeBrowser([VIDEO], [running(3.0)])  # the same moment, forever: frozen
	result = await YouTube(browser)._verify("tab1", 0.05)
	assert not result["ok"] and result["reason"] == "not_playing"


async def test_a_cookie_wall_is_handed_back_to_the_owner_and_nothing_is_opened():
	browser = FakeBrowser([], consent=True)
	result = await YouTube(browser).play("blinding lights")
	assert not result["ok"] and result["reason"] == "consent"
	assert all("watch?v=" not in url for url in browser.navigated)


async def test_nothing_that_resembles_the_request_means_no_match_and_nothing_plays():
	browser = FakeBrowser([{"title": "Cat falls off a sofa compilation", "channel": "Funny Pets", "url": "https://www.youtube.com/watch?v=zzz"}])
	result = await YouTube(browser).play("blinding lights by the weeknd")
	assert not result["ok"] and result["reason"] == "no_match" and result["seen"] == ["Cat falls off a sofa compilation"]
	assert all("watch?v=" not in url for url in browser.navigated)


async def test_not_that_one_never_picks_a_rejected_video_again():
	browser = FakeBrowser([VIDEO, OTHER], [running(1.0), running(1.1), running(2.0)])
	result = await YouTube(browser).play("blinding lights by the weeknd", exclude={VIDEO["url"]})
	assert result["ok"] and result["choice"] == OTHER and browser.navigated[-1] == OTHER["url"]


async def test_an_ad_is_waited_out_and_its_own_skip_button_is_used_when_there_is_one():
	browser = FakeBrowser([VIDEO], [{"ad": True, "skip_visible": True}, {"ad": True}, running(1.0), running(2.0)])
	result = await YouTube(browser)._verify("tab1", 5)
	assert result["ok"]
	skipped = [expression for kind, expression in browser.calls if kind == "evaluate" and "skip" in expression]
	assert len(skipped) == 1  # clicked only when the ad offered Skip


async def test_a_paused_video_is_started_with_the_users_request_as_the_gesture():
	browser = FakeBrowser([VIDEO], [{"has_video": True, "paused": True, "time": 0}, running(1.0), running(2.0)])
	result = await YouTube(browser)._verify("tab1", 5)
	assert result["ok"]
	starts = [params for method, params in browser.calls if method == "Runtime.evaluate"]
	assert starts and starts[0]["userGesture"] is True


async def test_controls_say_so_when_there_is_no_tab_instead_of_pretending():
	youtube = YouTube(FakeBrowser())
	assert await youtube.control("pause") == {"ok": False, "reason": "no_tab"}
	youtube.target_id = "closed-tab"  # remembered, but no longer open
	assert await youtube.control("pause") == {"ok": False, "reason": "no_tab"} and youtube.target_id is None


def test_a_cover_or_karaoke_version_loses_to_the_real_recording_unless_asked_for():
	cover = {"title": "Blinding Lights (Cover)", "channel": "Some Singer", "url": "c"}
	assert score("blinding lights", VIDEO) > score("blinding lights", cover)
	assert pick("blinding lights by the weeknd", [cover, VIDEO]) == VIDEO
	assert score("blinding lights cover", cover) > score("blinding lights", cover)
