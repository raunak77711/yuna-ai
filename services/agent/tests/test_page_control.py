"""The parts of operating pages that need no browser: what was said -> which tool, which control was meant, what
needs a yes, what each website may be used for, and what is kept away from the cloud voice."""

from __future__ import annotations

import asyncio
import io
import zipfile

import pytest

from test_assistant import KEY, make
from yuna_agent import intents
from yuna_agent.assistant import carries_own_words, route_locally
from yuna_agent.contracts import Action, ActionKind, EventType, Task, TaskStatus
from yuna_agent.desktop import DesktopError
from yuna_agent.documents import DocumentError, parse_document
from yuna_agent.events import EventBus
from yuna_agent.gemini import LiveBridge
from yuna_agent.permissions import PermissionGate
from yuna_agent.semantics import ordinal, resolve, risk_of
from yuna_agent.sites import SiteAccess, site_host
from yuna_agent.store import Store


@pytest.mark.parametrize("said,tool,args", [
	("open the second video", "open_item", {"number": 2}),
	("त्यो दोस्रो video खोल।", "open_item", {"number": 2}),
	("Open the third one", "open_item", {"number": 3}),
	("Tell me more about the second video", "item_details", {"number": 2}),
	("यो page मा के छ?", "describe_page", {}),
	("अलि तल scroll गर।", "scroll_page", {"direction": "down"}),
	("मेरो latest PDF upload गर।", "upload_file", {"kind": "pdf"}),
	("upload my latest photo", "upload_file", {"kind": "photo", "query": ""}),
	("What videos are on this page?", "list_content", {}),
	("read the next few videos", "list_content", {"more": True}),
	("keep scrolling", "keep_scrolling", {}),
	("What is this creator talking about?", "describe_video", {}),
	("go back", "go_back", {}),
	("where am i", "where_am_i", {}),
	("what's on my screen?", "describe_screen", {}),
	("start screen sharing", "screen_share", {"action": "start"}),
	("take a full page screenshot", "take_screenshot", {"target": "full_page"}),
	("open the camera", "camera", {"action": "open"}),
	("मेरो फोटो खिच।", "camera", {"action": "capture"}),
	("help me sign in", "sign_in", {}),
	("click the login button", "click_element", {"name": "login button"}),
])
def test_phrases_route_without_a_model(said, tool, args):
	routed = route_locally(said)
	assert routed is not None and routed[0] == tool, routed
	for key, value in args.items():
		assert routed[1].get(key) == value, routed


@pytest.mark.parametrize("said,tool,key,words", [
	("Post on LinkedIn saying Do not miss it. See you And then some!", "publish_post", "text", "Do not miss it. See you And then some!"),
	("post on linkedin saying Hello from Yuna’s test.", "publish_post", "text", "Hello from Yuna’s test."),
	("Type Mira KC into the name box", "type_into", "text", "Mira KC"),
	("type a into answer", "type_into", "text", "a"),
	("search YouTube for How To Fill A Form", "search_youtube", "query", "How To Fill A Form"),
])
def test_the_users_own_words_are_kept_whole(said, tool, key, words):
	assert carries_own_words(said)
	name, args = route_locally(said)
	assert name == tool and args[key] == words


@pytest.mark.parametrize("said,action", [
	("pause", "pause"), ("resume", "resume"), ("faster", "faster"), ("अलि छिटो", "faster"), ("slower", "slower"),
	("next video", "next"), ("अर्को video", "next"), ("previous", "previous"), ("stop scrolling", "stop"),
	("open youtube", None), ("stop", None),  # plain "stop" is the general stop, which also ends the scrolling
])
def test_short_words_steer_scrolling(said, action):
	assert intents.feed_control(said) == action


def test_post_it_is_a_yes_only_while_something_is_waiting():
	assert intents.classify("publish it", question_pending=False, approval_pending=True).kind == "approve"
	assert intents.classify("do not post it", question_pending=False, approval_pending=True).kind == "deny"
	assert intents.classify("publish it", question_pending=False, approval_pending=False).kind == "open"


def _button(name: str, **extra) -> dict:
	return {"id": name, "name": name, "role": "button", "in_viewport": True, **extra}


def test_controls_are_matched_by_meaning_and_look_alikes_are_asked_about():
	page = [_button("Log in"), _button("Show more"), _button("Download report"), _button("Download invoice")]
	assert resolve(page, "the login button")[0]["name"] == "Log in"
	assert resolve(page, "sign in")[0]["name"] == "Log in"
	element, choices = resolve(page, "download")
	assert element is None and [c["name"] for c in choices] == ["Download report", "Download invoice"]
	assert resolve(page, "the settings button") == (None, [])
	assert ordinal("दोस्रो") == 2 and ordinal("number 4") == 4 and ordinal("last") == -1


@pytest.mark.parametrize("name,risk", [
	("Buy now", "buy"), ("Place order", "buy"), ("Delete account", "delete"), ("Send", "send"), ("I agree", "agree"),
	("Sign out", "account"), ("Next", None), ("Show more", None), ("Search", None),
])
def test_what_needs_a_yes(name, risk):
	assert risk_of(_button(name), []) == risk


def test_publishing_needs_a_yes_when_something_was_written():
	written = {"role": "textbox", "name": "Post text", "value": "Hello"}
	assert risk_of(_button("Post"), [written]) == "publish"


def test_grants_are_per_host_looking_is_free_and_blocking_wins(tmp_path):
	sites = SiteAccess(Store(str(tmp_path), KEY))
	gate = PermissionGate(["allowed.example"], sites)
	assert site_host("https://WWW.Example.com:443/a") == "example.com"
	assert gate.capability_missing("https://example.com", "read") is None
	assert gate.capability_missing("https://example.com", "click")
	sites.grant("https://www.example.com/x", ["click"])
	assert gate.capability_missing("https://example.com/y", "click") is None
	assert gate.capability_missing("https://mail.example.com", "click")  # a subdomain is another site
	assert gate.capability_missing("https://example.com", "upload")  # one permission is not another
	sites.block("https://example.com")
	assert gate.capability_missing("https://example.com", "read")
	assert sites.revoke("https://example.com") and gate.capability_missing("https://example.com", "click")
	with pytest.raises(ValueError):
		sites.grant("https://example.com", ["everything"])


def test_an_upload_or_typed_text_is_refused_on_a_site_without_permission(tmp_path):
	gate = PermissionGate(["allowed.example"], SiteAccess(Store(str(tmp_path), KEY)))
	task = Task(kind="browse", goal="x", target_id="tab", target_url="https://other.example/", status=TaskStatus.running)
	for kind in (ActionKind.click, ActionKind.fill, ActionKind.upload, ActionKind.submit):
		action = Action(
			task_id=task.task_id, task_revision=task.revision, execution_generation=task.execution_generation, kind=kind,
			target_id="tab", element_id="e1", value="v",
		)
		assert not gate.authorize(action, task, "https://other.example/").allowed, kind


async def test_page_text_is_never_handed_to_the_cloud_voice():
	sent: list[str] = []

	class Session:
		async def send_realtime_input(self, text: str) -> None:
			sent.append(text)

	bus = EventBus()
	bridge = LiveBridge(gemini=None, controller=None)
	bridge.session = Session()
	_, queue = bus.subscribe()
	relay = asyncio.create_task(bridge._relay_loop(queue))
	bus.emit(EventType.say, {"text": "Balance: 12,345 rupees", "kind": "result", "private": True})
	bus.emit(EventType.say, {"text": "Opened YouTube.", "kind": "result"})
	await asyncio.sleep(0.1)
	relay.cancel()
	assert len(sent) == 1 and "Opened YouTube." in sent[0] and "12,345" not in sent[0]


# ---------------------------------------------------------------- Word, PowerPoint and Excel files read aloud


def _zip(parts: dict[str, str]) -> bytes:
	buffer = io.BytesIO()
	with zipfile.ZipFile(buffer, "w") as archive:
		for name, text in parts.items():
			archive.writestr(name, text)
	return buffer.getvalue()


W = 'xmlns:w="urn:word"'
R = 'xmlns:r="urn:rel"'


def _rels(**targets: str) -> str:
	return "<Relationships>" + "".join(f'<Relationship Id="{key}" Target="{value}"/>' for key, value in targets.items()) + "</Relationships>"


def test_word_headings_become_chapters():
	body = (f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Summary</w:t></w:r></w:p>'
		"<w:p><w:r><w:t>Sales rose </w:t></w:r><w:r><w:t>this year.</w:t></w:r></w:p></w:body></w:document>")
	doc = parse_document("report.docx", _zip({"word/document.xml": body}))
	assert [c.title for c in doc.chapters] == ["Summary"] and doc.chapters[0].paragraphs == ["Sales rose this year."]


def test_slides_are_read_in_the_order_they_are_shown():
	slide = lambda text: f'<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>'
	doc = parse_document("talk.pptx", _zip({
		"ppt/presentation.xml": f'<p:presentation xmlns:p="urn:p" {R}><p:sldIdLst><p:sldId id="1" r:id="b"/><p:sldId id="2" r:id="a"/></p:sldIdLst></p:presentation>',
		"ppt/_rels/presentation.xml.rels": _rels(a="slides/slide1.xml", b="slides/slide2.xml"),
		"ppt/slides/slide1.xml": slide("Thank you"), "ppt/slides/slide2.xml": slide("Welcome"),
	}))
	assert [c.paragraphs for c in doc.chapters] == [["Welcome"], ["Thank you"]]


def test_spreadsheet_rows_keep_their_columns_and_dates():
	doc = parse_document("bills.xlsx", _zip({
		"xl/workbook.xml": f'<workbook {R}><sheets><sheet name="Bills" r:id="s1"/></sheets></workbook>',
		"xl/_rels/workbook.xml.rels": _rels(s1="worksheets/sheet1.xml"),
		"xl/sharedStrings.xml": "<sst><si><t>Electricity</t></si></sst>",
		"xl/styles.xml": '<styleSheet><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
		"xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="2"><c r="A2" t="s"><v>0</v></c><c r="C2"><v>1250.0</v></c><c r="D2" s="1"><v>46368</v></c></row></sheetData></worksheet>',
	}))
	assert doc.chapters[0].title == "Bills"
	assert doc.chapters[0].paragraphs == ["Row 2: A Electricity; C 1250; D 12 December 2026."]


@pytest.mark.parametrize("name", ["a.docx", "a.pptx", "a.xlsx"])
def test_damaged_or_hostile_office_files_are_refused(name):
	with pytest.raises(DocumentError):
		parse_document(name, b"not a zip at all")
	hostile = '<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
	with pytest.raises(DocumentError):
		parse_document(name, _zip({"word/document.xml": hostile, "ppt/presentation.xml": hostile, "xl/workbook.xml": hostile}))


# ---------------------------------------------------------------- seeing the screen and the camera (fake desktop)

OCR = {"ok": True, "result": {"lines": [{"text": "Backup settings"}, {"text": "Error: the disk is full"}]}}
NOTEPAD = {"hwnd": 42, "title": "Backup - Notepad", "process": "notepad", "editable": False}


def _spoken_events(queue) -> list[dict]:
	out = []
	while not queue.empty():
		event = queue.get_nowait()
		if event.event_type == EventType.say:
			out.append(event.payload)
	return out


async def test_watching_shows_the_indicator_first_reports_errors_once_and_ends_on_stop(tmp_path):
	assistant, shell, bus, queue = make(tmp_path, {"ocr.read": OCR})
	assistant.context.foreground = dict(NOTEPAD)
	assistant.screen.every = 0.05
	assert (await assistant.run_tool("screen_share", {"action": "start"}))["ok"]
	await asyncio.sleep(0.3)
	assert shell.requests[0] == ("screen.share", {"state": "on", "label": "Backup - Notepad"})  # before any reading
	said = [p for p in _spoken_events(queue) if "disk is full" in p["text"]]
	assert len(said) == 1 and said[0]["private"]  # announced once, and never handed to a cloud voice

	await assistant.run_tool("screen_share", {"action": "pause"})
	await asyncio.sleep(0.1)
	reads = sum(cmd == "ocr.read" for cmd, _ in shell.requests)
	await asyncio.sleep(0.2)
	assert sum(cmd == "ocr.read" for cmd, _ in shell.requests) == reads  # paused means not looking

	assistant.cancel_all()  # "stop"
	await asyncio.sleep(0.2)
	assert assistant.screen.live is None and shell.requests[-1] == ("screen.share", {"state": "off", "label": ""})


async def test_no_indicator_means_no_watching(tmp_path):
	assistant, shell, bus, queue = make(tmp_path, {"screen.share": {"ok": False, "error": "I couldn't show the indicator."}, "ocr.read": OCR})
	assistant.context.foreground = dict(NOTEPAD)
	result = await assistant.run_tool("screen_share", {"action": "start"})
	await asyncio.sleep(0.2)
	assert not result["ok"] and assistant.screen.live is None
	assert not [cmd for cmd, _ in shell.requests if cmd == "ocr.read"]


async def test_the_screen_is_described_only_from_what_was_read(tmp_path):
	assistant, shell, bus, queue = make(tmp_path, {"ocr.read": OCR})
	assistant.context.foreground = dict(NOTEPAD)
	result = await assistant.screen.describe()
	assert result["private"] and "Error: the disk is full" in result["say"] and "without a model" in result["say"]
	assistant2, *_ = make(tmp_path, {"ocr.read": {"ok": True, "result": {"lines": []}}})
	assistant2.context.foreground = dict(NOTEPAD)
	assert "can't read any text" in (await assistant2.screen.describe())["say"]


class Answers:
	def __init__(self, *answers: bool) -> None:
		self.answers, self.asked = list(answers), []

	async def ask(self, kind, title, details=(), **_):
		self.asked.append(kind)
		return self.answers.pop(0)

	def deny_all(self) -> None:
		pass


async def test_the_camera_opens_only_after_a_yes(tmp_path):
	assistant, shell, bus, queue = make(tmp_path, {})
	assistant.confirmations = Answers(False, True)
	assert not (await assistant.screen.camera("open"))["ok"]
	assert not shell.requests  # refused: the desktop was never asked
	assert (await assistant.screen.camera("open"))["ok"]
	assert shell.requests == [("camera", {"action": "open"})]
	assistant.cancel_all()
	await asyncio.sleep(0.2)
	assert shell.requests[-1] == ("camera", {"action": "close"}) and not assistant.screen.camera_on


async def test_a_camera_window_closed_by_hand_is_asked_for_again(tmp_path):
	answers = {"camera": lambda args: {"ok": False, "error": "The camera isn't on."} if args["action"] == "capture" else {"ok": True, "result": {}}}
	assistant, shell, bus, queue = make(tmp_path, answers)
	assistant.confirmations = Answers(True, True)
	await assistant.screen.camera("open")
	with pytest.raises(DesktopError):  # the tool runner turns this into a spoken reason
		await assistant.screen.camera("capture")
	assert not assistant.screen.camera_on and assistant.confirmations.asked == ["camera"]
