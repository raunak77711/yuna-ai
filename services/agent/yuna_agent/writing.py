"""Writing into apps: emails, posts for X and LinkedIn, and requests for Claude Code in VS Code.

Yuna writes the draft (the local model by default; Gemini only if the owner put reasoning on Gemini), opens the place it
goes with the draft filled in, and stops. Sending, posting and publishing are the owner's own click: nothing here
presses keys, clicks, or calls a send API. Recipients are filled only with addresses the owner actually said.
(Publishing a post on request is a separate step in web.py, with the text shown and an approval for that one post.)
"""

from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import quote, urlencode

from .browser.pages import host

log = logging.getLogger("yuna.writing")

ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SPOKEN_ADDRESS = re.compile(r"\b([\w.+-]+) at ([\w-]+(?: dot [\w-]+)+)\b")
SIGNED_OUT = re.compile(r"accounts\.google\.com|workspace\.google\.com|/login|/signin|/sign-in|/i/flow/|authwall|/uas/", re.I)
POST_LIMITS = {"x": 280, "linkedin": 3000}
URI_LIMIT = 2000  # the shell's open.uri limit
CLAUDE_EXTENSION = "anthropic.claude-code"


def recipients(text: str) -> list[str]:
	"""Email addresses the owner said or typed ("sita at gmail dot com" counts). Names alone are never guessed."""
	spoken = SPOKEN_ADDRESS.sub(lambda m: f"{m.group(1)}@{m.group(2).replace(' dot ', '.')}", text)
	found: list[str] = []
	for address in ADDRESS.findall(spoken):
		address = address.rstrip(".").lower()
		if address not in found:
			found.append(address)
	return found


def split_email(text: str) -> tuple[str, str]:
	lines = text.strip().split("\n")
	match = re.match(r"^\s*subject\s*:\s*(.+)$", lines[0], re.I) if lines else None
	if not match:
		return "", text.strip()
	return match.group(1).strip(), "\n".join(lines[1:]).strip()


def fit_post(text: str, limit: int) -> tuple[str, bool]:
	"""The post within `limit` characters, cut at the last sentence end that fits (or a word end). True if it was cut."""
	text = text.strip().strip('"').strip()
	if len(text) <= limit:
		return text, False
	head = text[:limit]
	end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "), head.rfind(".\n"))
	if end > limit // 3:
		return head[: end + 1].strip(), True
	return head.rsplit(" ", 1)[0].rstrip(",;:") + "…", True


class WritingSkill:
	def __init__(self, assistant) -> None:
		self.a = assistant
		self.pages = assistant.browse.pages
		self.last_draft: tuple[str, str] | None = None  # (url, where) of the last composer, for "open the draft again"
		self.last_text = ""
		self.settle_s = 3.0  # time for VS Code to open a folder before the Claude link goes to it

	# ---------------------------------------------------------------- drafting

	async def _draft(self, kind: str, request: str) -> tuple[str | None, str]:
		brain = self.a.brain
		if not (brain and brain.available):
			return None, getattr(brain, "unavailable_reason", "") or "Writing a draft needs a local model. Choose one in Settings → AI models."
		signer = (self.a.store.preferences().get("name") or {}).get("value", "")
		async with self.a.busy("Writing the draft"):
			text = await brain.draft(kind, request, signer)
		if not (text or "").strip():
			return None, "I couldn't write the draft just now, so nothing was opened."
		return text.strip(), ""

	# ---------------------------------------------------------------- composers in the Yuna browser

	async def _open_composer(self, url: str, where: str, extra: str = "") -> dict:
		self.last_draft = (url, where)
		windows = getattr(self.a, "windows", None)
		if windows is not None and windows.uses_own_browser():  # where the owner is already signed in
			opened = await windows.open_in_browser(url)
			if not opened["ok"]:
				return opened
			return {"ok": True, "say": f"Your draft is open in {where}.{extra} Read it over and {'press Send' if where == 'Gmail' else 'post it'} yourself; I never send or post anything."}
		async with self.a.busy(f"Opening {where}"):
			tab = await self.a._with_browser(lambda: self.pages.open(url))
		landed = next((t["url"] for t in await self.pages.tabs() if t["id"] == tab), "")
		if not landed:
			return {"ok": False, "say": f"{where} didn't open."}
		if SIGNED_OUT.search(landed) or host(landed) != host(url):
			return {"ok": False, "say": f"{where} wants you to sign in first. Sign in once in the Yuna browser, then say “open the draft again”. Your draft is kept."}
		return {"ok": True, "say": f"Your draft is open in {where}.{extra} Read it over and {'press Send' if where == 'Gmail' else 'post it'} yourself; I never send or post anything."}

	async def open_draft_again(self) -> dict:
		if self.last_draft is None:
			return {"ok": False, "say": "There's no draft to open. Ask me to write one."}
		url, where = self.last_draft
		return await self._open_composer(url, where)

	async def write_email(self, request: str, to: str = "", subject: str = "", via: str = "") -> dict:
		addresses = recipients(f"{to} {request}")
		text, problem = await self._draft("email", request)
		if text is None:
			return {"ok": False, "say": problem}
		drafted_subject, body = split_email(text)
		subject = subject or drafted_subject
		names_someone = re.search(r"\bto (?!do\b|say\b|ask\b|tell\b)\w+", request) and not addresses
		note = " I left To empty because I don't know their email address." if names_someone else ""
		if via == "mail_app":
			uri = "mailto:" + ",".join(quote(a) for a in addresses) + "?" + urlencode({"subject": subject, "body": body}, quote_via=quote)
			if len(uri) <= URI_LIMIT:
				await self.a.desktop.call("open.uri", uri=uri)
				return {"ok": True, "say": f"Your draft is open in your mail app.{note} Read it over and press Send yourself; I never send anything."}
			note += " It was too long for your mail app's link, so it's in Gmail instead."
		params = {"view": "cm", "fs": "1"}
		if addresses:
			params["to"] = ",".join(addresses)
		params.update({"su": subject, "body": body})
		return await self._open_composer("https://mail.google.com/mail/?" + urlencode(params, quote_via=quote), "Gmail", note)

	async def write_post(self, platform: str, request: str) -> dict:
		platform = "x" if platform in ("x", "twitter") else "linkedin"
		text, problem = await self._draft(platform, request)
		if text is None:
			return {"ok": False, "say": problem}
		text, cut = fit_post(text, POST_LIMITS[platform])
		extra = " I shortened it to fit." if cut else ""
		self.last_text = text  # "post it" publishes this draft, after showing it again
		if platform == "x":
			return await self._open_composer("https://x.com/intent/post?" + urlencode({"text": text}, quote_via=quote), "X", extra)
		return await self._open_composer("https://www.linkedin.com/feed/?" + urlencode({"shareActive": "true", "text": text}, quote_via=quote), "LinkedIn", extra)

	# ---------------------------------------------------------------- Claude Code in VS Code

	async def ask_claude_code(self, prompt: str, project: str = "") -> dict:
		"""Open Claude Code's panel with the request filled in, via the extension's own link (vscode://anthropic.claude-code/
		open?prompt=…). The extension shows it for review; the owner sends it. Yuna never accepts or runs anything."""
		prompt = prompt.strip().rstrip(".")
		if not prompt:
			return {"ok": False, "say": "What should I ask Claude?"}
		prompt = prompt[0].upper() + prompt[1:]
		status = await self.a.desktop.call("vscode.claude")
		if not status.get("vscode"):
			return {"ok": False, "say": "VS Code isn't installed on this PC."}
		if not status.get("claude"):
			return {"ok": False, "say": "The Claude Code extension isn't installed in VS Code. Install it from the Extensions view (search “Claude Code”), then ask me again."}
		uri = f"vscode://{CLAUDE_EXTENSION}/open?" + urlencode({"prompt": prompt}, quote_via=quote)
		if len(uri) > URI_LIMIT:
			return {"ok": False, "say": "That request is too long to hand over by link. Try a shorter one."}
		opened = ""
		if project:
			found = await self.a.desktop.call("files.find", timeout=15, query=project, limit=3, folders=True)
			folders = found.get("files", [])
			if not folders:
				return {"ok": False, "say": f"I didn't find a folder called {project}, so I didn't open anything."}
			await self.a.desktop.call("open.uri", uri="vscode://file/" + folders[0]["path"].replace("\\", "/"))
			opened = f" in {folders[0]['name']}"
			await asyncio.sleep(self.settle_s)
		await self.a.desktop.call("open.uri", uri=uri)
		return {"ok": True, "say": f"Claude Code is open{opened} with your request filled in: “{prompt}”. Check it and send it yourself; I won't send it or accept any changes."}


	# ---------------------------------------------------------------- code

	async def write_code(self, request: str) -> dict:
		"""A new source file in Documents\\Yuna Code, opened to read. Yuna writes it and never runs it."""
		text, problem = await self._draft("code", request)
		if text is None:
			return {"ok": False, "say": problem}
		name, code = split_code(text, request)
		if not code:
			return {"ok": False, "say": "I couldn't write that code just now, so nothing was saved."}
		self.last_text = code
		saved = await self.a.desktop.call("code.save", name=name, text=code)
		lines = code.count("\n") + 1
		where = f"{saved['name']}, {lines} line{'s' if lines != 1 else ''}, in Documents, Yuna Code"
		if (await self.a.desktop.call("vscode.claude")).get("vscode"):
			await self.a.desktop.call("open.uri", timeout=20, uri="vscode://file/" + quote(saved["path"].replace("\\", "/"), safe="/:"))
			return {"ok": True, "say": f"I wrote {where}, and opened it in VS Code. Read it before you run it.", "path": saved["path"]}
		return {"ok": True, "say": f"I wrote {where}. Read it before you run it.", "path": saved["path"]}


EXTENSIONS = {
	"python": "py", "javascript": "js", "typescript": "ts", "html": "html", "css": "css", "java": "java", "c++": "cpp", "cpp": "cpp", "c#": "cs", "csharp": "cs", "go": "go", "rust": "rs",
	"php": "php", "ruby": "rb", "kotlin": "kt", "swift": "swift", "sql": "sql", "powershell": "ps1", "bash": "sh", "shell": "sh", "react": "jsx", "web page": "html", "website": "html", "c": "c",
}
FENCE = re.compile(r"```[\w+#-]*\n(?P<code>.*?)(?:```|\Z)", re.S)
FILE_NAME = re.compile(r"^\W*(?:file ?name:? ?)?(?P<n>[\w-]{1,50}\.(?P<x>[a-z]{1,5}))\W*$", re.I)


def split_code(text: str, request: str) -> tuple[str, str]:
	"""The file name the model proposed in the first lines (or one made from the request), and the bare code."""
	found = FENCE.search(text)
	named = next((m for line in text.splitlines()[:4] if (m := FILE_NAME.match(line.strip()))), None)
	code = (found.group("code") if found else text).strip("\n")
	first, _, rest = code.partition("\n")
	if FILE_NAME.match(first.strip()):
		code = rest.lstrip("\n")
	low = request.lower()
	extension = next((x for word, x in EXTENSIONS.items() if re.search(rf"(?<!\w){re.escape(word)}(?![\w+#])", low)), named.group("x").lower() if named else "txt")
	if named and named.group("x").lower() in EXTENSIONS.values():
		return named.group("n"), code.rstrip() + "\n" if code.strip() else ""
	words = [w for w in re.findall(r"[a-z]+", low) if w not in ("write", "a", "an", "me", "the", "that", "to", "code", "program", "script", "in", "for", "make", "create", "with", "and", *EXTENSIONS)]
	return "_".join(words[:4] or ["code"]) + f".{extension}", code.rstrip() + "\n" if code.strip() else ""


LANGUAGE = "|".join(re.escape(x) for x in sorted(EXTENSIONS, key=len, reverse=True))
CODE_ROUTES = [
	(re.compile(rf"^(?:write|create|make|code|generate|build)(?: me)?(?: an?| the| some)?(?: (?:simple|small|basic|quick|short))? (?:(?:{LANGUAGE}) )(?:code|program|script|function|app|class|page|game|file)?\b.*$|^(?:write|generate|make)(?: me)?(?: an?| some)? (?:code|program|script|function)\b.+$|^code (?:me )?an? .+$"), lambda m: ("write_code", {"request": m.string})),
]
