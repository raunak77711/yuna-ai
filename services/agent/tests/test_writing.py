"""Phase 5: writing into apps. Yuna drafts (local model by default), opens the composer with the draft filled in, and
stops there: nothing in these flows sends, posts, publishes, presses keys or clicks."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from test_assistant import KEY, FakeShell
from yuna_agent.assistant import Assistant, route_locally
from yuna_agent.desktop import DesktopBridge
from yuna_agent.events import EventBus
from yuna_agent.store import Store
from yuna_agent.writing import fit_post, recipients, split_email


class DraftBrain:
	available = True
	unavailable_reason = ""

	def __init__(self, text: str):
		self.text = text
		self.calls: list[tuple[str, str, str]] = []

	async def draft(self, kind, request, signer=""):
		self.calls.append((kind, request, signer))
		return self.text


class FakePages:
	"""The Yuna browser's page layer: records what was opened; `landing` says where the site actually took us."""

	def __init__(self, landing=None):
		self.opened: list[str] = []
		self.landing = landing

	async def open(self, url, reuse=None, timeout=20):
		self.opened.append(url)
		return "tab1"

	async def tabs(self):
		url = self.landing(self.opened[-1]) if self.landing else self.opened[-1]
		return [{"number": 1, "id": "tab1", "title": "", "url": url}]


def make(tmp_path, brain, answers=None, landing=None):
	bus = EventBus()
	bridge = DesktopBridge(bus)
	bridge.hello("test")
	store = Store(str(tmp_path), KEY)
	assistant = Assistant(bus, controller=None, desktop=bridge, brain=brain, store=store, browser=None)
	assistant.writing.pages = FakePages(landing)
	shell = FakeShell(bus, bridge, answers or {})
	return assistant, shell, store


NEVER = {"keys.press", "uia.find", "text.type"}  # nothing in these flows presses, clicks or types


@pytest.mark.parametrize(
	("said", "tool", "args"),
	[
		("Write an email to ram@example.com about the meeting tomorrow", "write_email", {"request": "write an email to ram@example.com about the meeting tomorrow"}),
		("draft an email to my boss asking for leave on Friday", "write_email", {"request": "draft an email to my boss asking for leave on friday"}),
		("write an email in outlook to sita about the invoice", "write_email", {"request": "write an email in outlook to sita about the invoice", "via": "mail_app"}),
		("Write a tweet about our launch", "write_post", {"platform": "x", "request": "write a tweet about our launch"}),
		("draft a post on x about the monsoon", "write_post", {"platform": "x", "request": "draft a post on x about the monsoon"}),
		("write a LinkedIn post about my new job", "write_post", {"platform": "linkedin", "request": "write a linkedin post about my new job"}),
		("Ask Claude to fix the login bug", "ask_claude_code", {"prompt": "fix the login bug"}),
		("ask claude in vs code to add tests for the parser", "ask_claude_code", {"prompt": "add tests for the parser"}),
		("open vs code and ask claude to explain this project", "ask_claude_code", {"prompt": "explain this project"}),
		("open the yuna project in vs code and ask claude to write a readme", "ask_claude_code", {"prompt": "write a readme", "project": "yuna"}),
	],
)
def test_writing_phrases(said, tool, args):
	assert route_locally(said) == (tool, args)


def test_spoken_and_typed_addresses_only():
	assert recipients("email ram@example.com and sita at gmail dot com about it") == ["ram@example.com", "sita@gmail.com"]
	assert recipients("email my boss about leave") == []


def test_split_email_takes_the_subject_line():
	assert split_email("Subject: Leave on Friday\n\nDear Sir,\nI'd like Friday off.\n\nRegards,\nRam") == ("Leave on Friday", "Dear Sir,\nI'd like Friday off.\n\nRegards,\nRam")
	assert split_email("Hi team,\nsee you.") == ("", "Hi team,\nsee you.")


def test_posts_for_x_fit_280_characters_at_a_sentence_end():
	text, cut = fit_post("A" * 150 + ". " + "B" * 150 + ".", 280)
	assert text == "A" * 150 + "." and cut is True
	assert fit_post("Short.", 280) == ("Short.", False)


async def test_email_opens_gmail_compose_with_the_draft_and_never_sends(tmp_path):
	brain = DraftBrain("Subject: Tomorrow's meeting\n\nHi Ram,\nShall we meet at 10?\n\nThanks")
	assistant, shell, store = make(tmp_path, brain)
	store.set_preference("name", "Ales")
	result = await assistant.run_tool("write_email", {"request": "write an email to ram@example.com about the meeting tomorrow"})
	assert result["ok"], result
	assert brain.calls[0][0] == "email" and brain.calls[0][2] == "Ales"
	url = urlparse(assistant.writing.pages.opened[0])
	query = parse_qs(url.query)
	assert url.netloc == "mail.google.com" and query["view"] == ["cm"]
	assert query["to"] == ["ram@example.com"] and query["su"] == ["Tomorrow's meeting"] and query["body"][0].startswith("Hi Ram,")
	assert "send" in result["say"].lower() and "never" in result["say"].lower()
	assert not {cmd for cmd, _ in shell.requests} & NEVER


async def test_unknown_recipient_leaves_to_empty_and_says_so(tmp_path):
	assistant, _, _ = make(tmp_path, DraftBrain("Subject: Leave\n\nDear Sir, ..."))
	result = await assistant.run_tool("write_email", {"request": "draft an email to my boss asking for leave"})
	query = parse_qs(urlparse(assistant.writing.pages.opened[0]).query)
	assert "to" not in query
	assert "address" in result["say"]


async def test_email_in_the_mail_app_uses_mailto(tmp_path):
	assistant, shell, _ = make(tmp_path, DraftBrain("Subject: Invoice\n\nHello,\nattached."))
	result = await assistant.run_tool("write_email", {"request": "email sita@example.com about the invoice", "via": "mail_app"})
	assert result["ok"]
	cmd, args = shell.requests[-1]
	assert cmd == "open.uri" and args["uri"].startswith("mailto:sita%40example.com?") and "subject=Invoice" in args["uri"]
	assert assistant.writing.pages.opened == []


async def test_signed_out_gmail_is_reported_not_claimed(tmp_path):
	assistant, _, _ = make(tmp_path, DraftBrain("Subject: x\n\nbody"), landing=lambda url: "https://accounts.google.com/v3/signin/identifier?continue=x")
	result = await assistant.run_tool("write_email", {"request": "write an email about lunch"})
	assert result["ok"] is False and "sign in" in result["say"].lower()
	again = await assistant.run_tool("open_draft_again", {})
	assert assistant.writing.pages.opened[-1] == assistant.writing.pages.opened[0] and again["ok"] is False


async def test_post_for_x_opens_the_prefilled_composer(tmp_path):
	assistant, shell, _ = make(tmp_path, DraftBrain("Kathmandu's monsoon is finally here."))
	result = await assistant.run_tool("write_post", {"platform": "x", "request": "post about the monsoon"})
	url = urlparse(assistant.writing.pages.opened[0])
	assert (url.netloc, url.path) == ("x.com", "/intent/post") and parse_qs(url.query)["text"] == ["Kathmandu's monsoon is finally here."]
	assert result["ok"] and "post it yourself" in result["say"].lower()
	assert not {cmd for cmd, _ in shell.requests} & NEVER


async def test_linkedin_post_opens_the_share_box(tmp_path):
	assistant, _, _ = make(tmp_path, DraftBrain("Thrilled to start a new role."))
	await assistant.run_tool("write_post", {"platform": "linkedin", "request": "about my new job"})
	url = urlparse(assistant.writing.pages.opened[0])
	query = parse_qs(url.query)
	assert url.netloc == "www.linkedin.com" and query["shareActive"] == ["true"] and query["text"] == ["Thrilled to start a new role."]


async def test_no_model_means_no_draft_and_nothing_opened(tmp_path):
	class Off:
		available = False
		unavailable_reason = "The local model isn't downloaded yet."

	assistant, _, _ = make(tmp_path, Off())
	result = await assistant.run_tool("write_post", {"platform": "x", "request": "about rain"})
	assert result["ok"] is False and "downloaded" in result["say"]
	assert assistant.writing.pages.opened == []


async def test_claude_code_gets_the_prompt_through_its_link_only(tmp_path):
	answers = {"vscode.claude": {"result": {"vscode": True, "claude": "2.1.337"}}}
	assistant, shell, _ = make(tmp_path, None, answers)
	result = await assistant.run_tool("ask_claude_code", {"prompt": "fix the login bug"})
	assert result["ok"], result
	cmd, args = shell.requests[-1]
	assert cmd == "open.uri" and args["uri"] == "vscode://anthropic.claude-code/open?prompt=Fix%20the%20login%20bug"
	assert "won't send" in result["say"]
	assert not {cmd for cmd, _ in shell.requests} & NEVER


async def test_claude_code_opens_the_named_project_first(tmp_path):
	answers = {
		"vscode.claude": {"result": {"vscode": True, "claude": "2.1.337"}},
		"files.find": {"result": {"files": [{"name": "yuna-ai", "path": "C:\\Users\\me\\Desktop\\yuna-ai", "kind": "folder"}]}},
	}
	assistant, shell, _ = make(tmp_path, None, answers)
	assistant.writing.settle_s = 0
	await assistant.run_tool("ask_claude_code", {"prompt": "write a readme", "project": "yuna"})
	uris = [args["uri"] for cmd, args in shell.requests if cmd == "open.uri"]
	assert uris[0] == "vscode://file/C:/Users/me/Desktop/yuna-ai" and uris[1].startswith("vscode://anthropic.claude-code/open?prompt=")


async def test_missing_extension_is_said_plainly(tmp_path):
	assistant, shell, _ = make(tmp_path, None, {"vscode.claude": {"result": {"vscode": True, "claude": None}}})
	result = await assistant.run_tool("ask_claude_code", {"prompt": "fix it"})
	assert result["ok"] is False and "extension isn't installed" in result["say"]
	assert [cmd for cmd, _ in shell.requests] == ["vscode.claude"]


async def test_drafts_are_audited_without_their_text(tmp_path):
	assistant, _, store = make(tmp_path, DraftBrain("Hello."))
	await assistant.run_tool("write_post", {"platform": "x", "request": "say hello to everyone secretly"})
	entry = store.audit()[0]
	assert entry["tool"] == "write_post" and entry["permission"] == "change" and "secretly" not in entry["summary"]
