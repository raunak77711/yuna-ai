"""End to end in a real (headless) Chrome against the local fixture sites: what was said, through the controller and
PermissionGate, to what the page really did. Nothing is faked except the Windows desktop (files, image saving).

Skipped where there is no Chrome or no services/fixtures folder (the Docker test image). Run on the host:
    python -m pytest services/agent/tests/test_live_browser.py
YUNA_TEST_CHROME can point at another Chrome or Edge.
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from test_assistant import KEY
from yuna_agent import feed as feed_module
from yuna_agent.assistant import Assistant
from yuna_agent.browser.session import BrowserSession
from yuna_agent.config import Settings
from yuna_agent.confirm import Confirmations
from yuna_agent.contracts import ActionKind, EventType, TaskStatus
from yuna_agent.controller import Controller
from yuna_agent.desktop import DesktopBridge
from yuna_agent.events import EventBus
from yuna_agent.permissions import PermissionGate
from yuna_agent.sites import SiteAccess
from yuna_agent.store import Store

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "server.py"


def _find_chrome() -> str | None:
	candidates = [
		os.environ.get("YUNA_TEST_CHROME", ""),
		r"C:\Program Files\Google\Chrome\Application\chrome.exe",
		r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
		shutil.which("chromium") or "", shutil.which("google-chrome") or "",
	]
	return next((path for path in candidates if path and Path(path).is_file()), None)


CHROME = _find_chrome()
pytestmark = pytest.mark.skipif(not CHROME or not FIXTURES.is_file(), reason="needs a local Chrome and services/fixtures")


@pytest.fixture(scope="module")
def site():
	spec = importlib.util.spec_from_file_location("yuna_fixtures", FIXTURES)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
	thread = threading.Thread(target=server.serve_forever, daemon=True)
	thread.start()
	module.BASE = f"http://127.0.0.1:{server.server_address[1]}"
	yield module
	server.shutdown()


@pytest.fixture(scope="module")
def chrome_port():
	profile = tempfile.mkdtemp(prefix="yuna-test-chrome-")
	process = subprocess.Popen(
		[CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}", "--no-first-run",
		 "--no-default-browser-check", "--disable-gpu", "--window-size=1200,900", "about:blank"],
		stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
	)
	marker = Path(profile) / "DevToolsActivePort"
	deadline = time.time() + 20
	while not (marker.is_file() and marker.read_text().strip()):
		assert time.time() < deadline and process.poll() is None, "Chrome didn't start"
		time.sleep(0.1)
	yield int(marker.read_text().split("\n")[0])
	if os.name == "nt":  # the whole tree of the Chrome this test started, nothing else
		subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
	else:
		process.kill()
	process.wait(timeout=10)
	shutil.rmtree(profile, ignore_errors=True)


class Rig:
	"""Yuna with a real browser. `answers` decides each yes/no card; `shell` plays the Windows side."""

	def __init__(self, tmp_path, port: int, base: str) -> None:
		self.base = base
		self.bus = EventBus()
		self.browser = BrowserSession("127.0.0.1", port)
		self.store = Store(str(tmp_path), KEY)
		self.sites = SiteAccess(self.store)
		# The fixtures are deliberately NOT an allowed domain: acting on them has to be granted like any website.
		self.gate = PermissionGate(["allowed.invalid"], self.sites)
		self.controller = Controller(self.bus, self.browser, self.gate, self.store, Settings())
		self.desktop = DesktopBridge(self.bus)
		self.desktop.hello("test")
		self.confirmations = Confirmations(self.bus, ttl_s=20)
		self.assistant = Assistant(self.bus, self.controller, self.desktop, None, self.store, self.browser)
		self.controller.assistant = self.assistant
		self.controller.confirmations = self.assistant.confirmations = self.confirmations
		self.assistant.web.settle = 0.3
		self.assistant.web.sign_in_poll = 0.2
		self.confirm_answer: dict[str, bool] = {}  # kind -> answer; default yes
		self.asked: list[dict] = []
		self.said: list[str] = []
		self.private: list[str] = []
		self.requests: list[tuple[str, dict]] = []
		self.files: list[dict] = []
		_, self.queue = self.bus.subscribe()
		self.pump = asyncio.create_task(self._pump())

	async def _pump(self) -> None:
		while True:
			event = await self.queue.get()
			if event.event_type == EventType.say:
				self.said.append(event.payload["text"])
				if event.payload.get("private"):
					self.private.append(event.payload["text"])
			elif event.event_type == EventType.confirm and event.payload["state"] == "pending":
				self.asked.append(event.payload)
				kind = event.payload["kind"]
				if kind in self.confirm_answer or "*" not in self.confirm_answer:
					self.confirmations.resolve(event.payload["confirm_id"], self.confirm_answer.get(kind, True))
			elif event.event_type == EventType.desktop_request:
				self._desktop(event.payload)

	def _desktop(self, payload: dict) -> None:
		cmd, args = payload["cmd"], payload["args"]
		self.requests.append((cmd, args))
		result: dict = {}
		if cmd == "files.find":
			result = {"files": [f for f in self.files if not args.get("extensions") or f["name"].rsplit(".", 1)[-1] in args["extensions"]]}
		elif cmd == "image.save":
			result = {"path": "C:\\Users\\me\\Pictures\\Screenshots\\Yuna page.png"}
		self.desktop.resolve(payload["request_id"], True, result, None)

	async def open(self, path: str) -> str:
		result = await self.assistant.run_tool("browse", {"site": self.base + path}, announce=False)
		assert result["ok"], result
		return self.assistant.browse.tab

	async def settle(self) -> None:
		for _ in range(3):
			running = [t for t in self.assistant._lanes.values() if not t.done()]
			if running:
				await asyncio.wait(running, timeout=25)
			await asyncio.sleep(0.05)

	async def say(self, words: str) -> str:
		"""Say something, wait for the work it starts, and return what Yuna said back."""
		before = len(self.said)
		await self.controller.utterance(words, "voice")
		await self.settle()
		return " ".join(self.said[before:])

	async def js(self, expression: str):
		return await self.browser.evaluate(self.assistant.browse.tab, expression)

	async def until(self, condition, timeout: float = 15):
		deadline = time.time() + timeout
		while time.time() < deadline:
			value = condition()
			if asyncio.iscoroutine(value):
				value = await value
			if value:
				return value
			await asyncio.sleep(0.1)
		raise AssertionError(f"timed out; said: {self.said[-6:]}")

	async def close(self) -> None:
		self.assistant.cancel_all()
		await self.controller.stop()
		await asyncio.sleep(0.1)
		for tab in await self.assistant.browse.pages.tabs():
			if tab["url"] != "about:blank":
				await self.browser.evaluate(tab["id"], "localStorage.clear()")
		tabs = await self.assistant.browse.pages.tabs()
		await self.browser.open_url("about:blank")
		for tab in tabs:
			await self.assistant.browse.pages.close(tab["id"])
		self.pump.cancel()
		await self.browser.close()


@pytest.fixture
async def rig(tmp_path, site, chrome_port):
	site.SUBMISSIONS["posts"].clear()
	r = Rig(tmp_path, chrome_port, site.BASE)
	r.site_module = site
	await r.browser.ensure_connected()
	yield r
	await r.close()


# ---------------------------------------------------------------- A: the managed browser


async def test_websites_open_in_yunas_browser_never_the_default_one(rig):
	for words in ("open youtube", "youtube खोल।", "open gmail"):
		assistant = rig.assistant
		opened: list[str] = []

		async def fake(url, opened=opened):
			opened.append(url)
			return assistant.browse.tab or "tab"

		assistant.browse._show = fake
		await rig.say(words)
		assert opened and opened[0].startswith("https://"), words
	assert not [c for c, _ in rig.requests if c == "open.uri"]


async def test_the_same_address_is_not_opened_twice(rig):
	first = await rig.open("/videos")
	await rig.open("/videos/watch?v=1")
	count = len(await rig.assistant.browse.pages.tabs())
	assert await rig.open("/videos") == first
	assert len(await rig.assistant.browse.pages.tabs()) == count


# ---------------------------------------------------------------- B: what's on the page, and follow-ups


async def test_videos_are_read_in_page_order_with_their_channels(rig):
	await rig.open("/videos")
	on_page = await rig.js("window.__videos.map(v => [v[0], v[1]])")
	said = await rig.say("What videos are on this page?")
	positions = [said.index(title) for title, _ in on_page[:5]]
	assert positions == sorted(positions), said
	assert all(channel in said for _, channel in on_page[:5])
	assert on_page[5][0] not in said  # five at a time, not a flood
	assert rig.private and on_page[0][0] in rig.private[-1]  # page text never goes to a cloud voice

	more = await rig.say("read the next few videos")
	assert on_page[5][0] in more and "6:" in more and on_page[0][0] not in more
	assert not rig.asked  # reading needs no permission


async def test_follow_ups_open_the_right_item_and_go_back(rig):
	await rig.open("/videos")
	await rig.say("list the videos")
	details = await rig.say("Tell me more about the second video")
	assert "Cooking dal bhat for twenty people" in details and "Kitchen of Mina" in details

	said = await rig.say("Open the third one")
	assert await rig.js("location.search") == "?v=3"
	assert "A quiet hour of rain" in said
	assert not rig.asked  # opening a link the user asked for needs no click permission

	about = await rig.say("what is this video about")
	assert "can't listen to the video" in about and "mountain names" in about  # from the page's own description

	await rig.say("go back")
	assert await rig.js("location.pathname") == "/videos"
	await rig.say("त्यो दोस्रो video खोल।")
	assert await rig.js("location.search") == "?v=2"


async def test_nepali_page_question(rig):
	await rig.open("/videos")
	said = await rig.say("यो page मा के छ?")
	assert "Recommended" in said and "items" in said


# ---------------------------------------------------------------- H/I: hands-free operation with per-site permission


async def test_click_by_name_asks_once_per_site_then_remembers(rig):
	await rig.open("/videos")
	said = await rig.say("click show more")
	assert [c["kind"] for c in rig.asked] == ["site"]
	assert await rig.js("document.querySelectorAll('.card').length") == 12, said
	await rig.say("click show more")
	assert len(rig.asked) == 1 and "click" in rig.sites.capabilities(rig.base)


async def test_refusing_the_site_means_nothing_is_clicked(rig):
	await rig.open("/videos")
	rig.confirm_answer["site"] = False
	said = await rig.say("click show more")
	assert "won't" in said
	assert await rig.js("document.querySelectorAll('.card').length") == 9
	assert not rig.sites.capabilities(rig.base)


async def test_typing_by_voice_and_never_into_a_password(rig):
	await rig.open("/social/login")
	await rig.say("type mira@example.test into email")
	assert await rig.js("document.getElementById('email').value") == "mira@example.test"
	said = await rig.say("type hunter2 into password")
	assert "never type passwords" in said
	assert await rig.js("document.getElementById('password').value") == ""


async def test_a_deleting_button_needs_a_yes_bound_to_it(rig):
	await rig.open("/social/login")
	await rig.js("localStorage.setItem('ripple-signed-in','1')")
	await rig.open("/social/feed")
	task = asyncio.create_task(rig.say("click delete account"))
	await rig.until(lambda: rig.controller.task and rig.controller.task.status == TaskStatus.needs_approval)
	assert await rig.js("window.__clicks.delete") == 0
	await rig.controller.utterance("no", "voice")
	await task
	await rig.settle()
	assert await rig.js("window.__clicks.delete") == 0

	task = asyncio.create_task(rig.say("click delete account"))
	await rig.until(lambda: rig.controller.task.status == TaskStatus.needs_approval)
	await rig.controller.utterance("yes", "voice")
	await task
	await rig.settle()
	assert await rig.js("window.__clicks.delete") == 1
	assert rig.controller.task.status == TaskStatus.completed


# ---------------------------------------------------------------- C: sign in, resume, publish once after approval


async def _sign_in_as_the_user(rig) -> None:
	await rig.until(lambda: rig.controller.task and rig.controller.task.kind == "sign_in" and rig.controller.task.status == TaskStatus.needs_input)
	await asyncio.sleep(0.3)
	assert await rig.js("location.pathname") == "/social/login"
	await rig.js(
		"document.getElementById('email').value='demo@example.test'; document.getElementById('password').value='correct-horse';"
		"document.getElementById('signin').requestSubmit()"
	)


async def test_publish_waits_for_sign_in_resumes_and_posts_once_after_approval(rig):
	rig.assistant.web.composers["linkedin"] = rig.base + "/social/feed"
	await rig.open("/videos")
	task = asyncio.create_task(rig.say("post on linkedin saying Hello from Yuna's test."))
	await _sign_in_as_the_user(rig)
	await rig.until(lambda: rig.controller.task.kind == "publish" and rig.controller.task.status == TaskStatus.needs_approval)
	# Shown and read back exactly, and nothing sent yet. Capitals are the user's own.
	assert await rig.js("window.__clicks.post") == 0
	assert ("Post", "Hello from Yuna's test.") in rig.controller.task.approval.summary
	assert any("Hello from Yuna's test." in line for line in rig.said)
	await rig.controller.utterance("yes, publish it", "voice")
	await task
	await rig.settle()
	assert [p["text"] for p in _posts(rig)] == ["Hello from Yuna's test."]
	assert rig.controller.task.status == TaskStatus.completed
	assert any("Published" in line for line in rig.said)
	assert "correct-horse" not in json.dumps([rig.said, rig.asked, rig.store.audit(), rig.store.activity()])


def _posts(rig) -> list[dict]:
	"""What really arrived at the test site's server."""
	return rig.site_module.SUBMISSIONS["posts"]


async def test_saying_no_or_stop_publishes_nothing(rig):
	rig.assistant.web.composers["linkedin"] = rig.base + "/social/feed"
	await rig.open("/social/login")
	await rig.js("localStorage.setItem('ripple-signed-in','1')")
	for answer in ("no", "stop"):
		task = asyncio.create_task(rig.say("post on linkedin saying Do not send this"))
		await rig.until(lambda: rig.controller.task and rig.controller.task.status == TaskStatus.needs_approval)
		await rig.controller.utterance(answer, "voice")
		await task
		await rig.settle()
		await asyncio.sleep(0.3)
		assert await rig.js("window.__clicks.post") == 0
		assert rig.controller.task.status == TaskStatus.cancelled, answer
	assert _posts(rig) == []


async def test_text_changed_after_approval_is_not_published(rig):
	rig.assistant.web.composers["linkedin"] = rig.base + "/social/feed"
	await rig.open("/social/login")
	await rig.js("localStorage.setItem('ripple-signed-in','1')")
	task = asyncio.create_task(rig.say("post on linkedin saying The agreed words"))
	await rig.until(lambda: rig.controller.task and rig.controller.task.status == TaskStatus.needs_approval)
	await rig.js("document.getElementById('text').innerText = 'Something else entirely'")
	await rig.controller.utterance("yes", "voice")
	await task
	await rig.settle()
	assert await rig.js("window.__clicks.post") == 0 and _posts(rig) == []
	assert "changed after you approved" in " ".join(rig.said)


async def test_stop_while_waiting_for_sign_in_ends_it(rig):
	rig.assistant.web.composers["linkedin"] = rig.base + "/social/feed"
	await rig.open("/videos")
	task = asyncio.create_task(rig.say("post on linkedin saying Never sent"))
	await rig.until(lambda: rig.controller.task and rig.controller.task.kind == "sign_in")
	await rig.controller.utterance("Stop गर।", "voice")
	await task
	await rig.settle()
	assert rig.controller.task.status == TaskStatus.cancelled
	await rig.js("localStorage.setItem('ripple-signed-in','1'); location.href='/social/feed'")
	await asyncio.sleep(1)
	assert await rig.js("window.__clicks.post") == 0 and _posts(rig) == []


# ---------------------------------------------------------------- D: short videos


@pytest.fixture
def quick_feed(monkeypatch):
	monkeypatch.setattr(feed_module, "INTERVAL", 0.6)
	monkeypatch.setattr(feed_module, "FASTEST", 0.3)


async def _showing(rig) -> str:
	current = (await rig.browser.feed(rig.assistant.browse.tab)).get("current") or {}
	return current.get("title", "")


@pytest.mark.parametrize("path", ["/videos/shorts", "/videos/shorts?mode=keys"])
async def test_keep_scrolling_pause_resume_and_stop(rig, quick_feed, path):
	await rig.open(path)
	await asyncio.sleep(0.5)
	first = await _showing(rig)
	assert first == "Momos folded in ten seconds"
	await rig.say("keep scrolling")
	await rig.until(lambda: rig.assistant.feed.moves >= 2)

	await rig.say("pause")
	await asyncio.sleep(0.3)
	paused_at = await _showing(rig)
	await asyncio.sleep(1.5)
	assert await _showing(rig) == paused_at != first

	said = await rig.say("what is this video about")
	assert paused_at in said

	await rig.say("resume")
	await rig.until(lambda: _changed(rig, paused_at))

	await rig.say("stop")
	stopped_at = await _showing(rig)
	await asyncio.sleep(1.8)
	assert await _showing(rig) == stopped_at and not rig.assistant.feed.running
	assert await rig.js("window.__clicks.like + window.__clicks.follow") == 0
	assert not rig.asked


async def _changed(rig, before: str) -> bool:
	return await _showing(rig) != before


async def test_next_faster_slower_and_replacement_ends_scrolling(rig, quick_feed):
	await rig.open("/videos/shorts")
	await asyncio.sleep(0.5)
	await rig.say("keep scrolling")
	rig.assistant.feed.interval = 60
	await rig.say("next video")
	await rig.say("अर्को video")
	assert await _showing(rig) == "Painting a wave with one brush"
	await rig.say("previous")
	assert await _showing(rig) == "A dog learns the doorbell"
	assert "36 seconds" in await rig.say("faster")
	assert "58 seconds" in await rig.say("slower")
	await rig.say("what tabs are open")  # a different request replaces the scroll
	assert not rig.assistant.feed.running


async def test_leaving_the_feed_ends_scrolling(rig, quick_feed):
	await rig.open("/videos/shorts")
	await asyncio.sleep(0.5)
	await rig.say("keep scrolling")
	await rig.js("location.href = '/videos'")
	await rig.until(lambda: not rig.assistant.feed.running)


# ---------------------------------------------------------------- G: attaching a file


def _file(tmp_path, name: str, body: bytes = b"%PDF-1.4 test") -> dict:
	path = tmp_path / name
	path.write_bytes(body)
	return {"name": name, "path": str(path), "modified": "2026-12-12T10:00:00"}


async def test_latest_pdf_is_attached_after_a_yes_and_not_submitted(rig, tmp_path):
	rig.files = [_file(tmp_path, "report-final.pdf"), _file(tmp_path, "old.pdf")]
	await rig.open("/upload")
	said = await rig.say("मेरो latest PDF upload गर।")
	assert [c["kind"] for c in rig.asked] == ["site_upload", "upload"]
	assert ["File", "report-final.pdf"] in rig.asked[-1]["details"]
	assert await rig.js("document.getElementById('report').files[0].name") == "report-final.pdf"
	assert "haven't submitted" in said
	assert await rig.js("window.__submitted") == 0
	assert ("files.check_upload", {"path": rig.files[0]["path"]}) in rig.requests


async def test_no_means_no_file_and_two_matches_are_asked_about(rig, tmp_path):
	rig.files = [_file(tmp_path, "tax-2025.pdf"), _file(tmp_path, "tax-2024.pdf")]
	await rig.open("/upload")
	said = await rig.say("attach my pdf called tax")
	assert "more than one" in said and "tax-2024.pdf" in said
	rig.confirm_answer["upload"] = False
	await rig.say("attach number two")
	assert ["File", "tax-2024.pdf"] in rig.asked[-1]["details"]
	assert await rig.js("document.getElementById('report').files.length") == 0


# ---------------------------------------------------------------- E: pictures of the page


async def test_full_page_screenshot_is_captured_and_saved(rig):
	await rig.open("/videos")
	await rig.say("take a full page screenshot")
	saved = next(args for cmd, args in rig.requests if cmd == "image.save")
	image = base64.b64decode(saved["data_b64"])
	assert image.startswith(b"\x89PNG") and len(image) > 3000
	assert rig.assistant.context.last_files[0]["name"] == "Yuna page.png"


# ---------------------------------------------------------------- J: the gate still holds


async def test_stale_and_blocked_actions_are_refused(rig):
	tab = await rig.open("/videos")
	await rig.say("click show more")
	page = await rig.browser.page_map(tab)
	button = next(e for e in page["elements"] if e["name"] == "Show more")
	task = rig.controller.new_page_task(tab, page["url"], "test")
	await rig.controller.stop()  # "stop" lands between planning the click and sending it
	result = await rig.controller.act(task, ActionKind.click, button["id"])
	assert not result.ok and result.outcome == "refused" and result.detail == "task is cancelled"

	rig.sites.block(rig.base)
	task = rig.controller.new_page_task(tab, page["url"], "test")
	result = await rig.controller.act(task, ActionKind.click, button["id"])
	assert not result.ok and "blocked" in result.detail
	assert await rig.js("document.querySelectorAll('.card').length") == 12
	assert "blocked" in await rig.say("click show more")
