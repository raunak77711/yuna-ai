"""Matching what the user said to what's on the page, and deciding which actions need a yes first. Pure functions over
the page map (browser/pagemap.js); no model, no browser."""

from __future__ import annotations

import re

ORDINALS = {
	"first": 1, "1st": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3, "3rd": 3, "three": 3, "fourth": 4, "4th": 4, "four": 4,
	"fifth": 5, "5th": 5, "five": 5, "sixth": 6, "6th": 6, "six": 6, "seventh": 7, "7th": 7, "seven": 7, "eighth": 8, "8th": 8, "eight": 8,
	"ninth": 9, "9th": 9, "nine": 9, "tenth": 10, "10th": 10, "ten": 10, "last": -1,
	"पहिलो": 1, "दोस्रो": 2, "तेस्रो": 3, "चौथो": 4, "पाँचौं": 5, "पाँचौ": 5, "अन्तिम": -1,
	"pahilo": 1, "dosro": 2, "doshro": 2, "tesro": 3, "chautho": 4, "panchau": 5,
}
ORDINAL = "(?:" + "|".join(sorted((re.escape(word) for word in ORDINALS), key=len, reverse=True)) + r"|\d{1,2}(?:st|nd|rd|th)?)"


def ordinal(text: str) -> int | None:
	"""'third' / 'दोस्रो' / 'number 4' -> 3 / 2 / 4; -1 means the last one."""
	text = (text or "").strip().lower()
	if text in ORDINALS:
		return ORDINALS[text]
	match = re.search(r"\d{1,2}", text)
	return int(match.group()) if match else None


def plain(text: str) -> str:
	return re.sub(r"\s+", " ", re.sub(r"[^\wऀ-ॿ]+", " ", (text or "").lower())).strip()


# Words that say what kind of control is meant rather than what it's called.
ROLE_WORDS = {
	"button": ("button",), "link": ("link",), "box": ("textbox", "searchbox", "combobox"), "field": ("textbox", "searchbox", "combobox"),
	"input": ("textbox", "searchbox"), "bar": ("searchbox", "textbox"), "tab": ("tab", "link"), "checkbox": ("checkbox",),
	"menu": ("button", "menuitem"), "dropdown": ("combobox",), "heading": ("heading",), "बटन": ("button",), "लिंक": ("link",),
}
SYNONYMS = {
	"login": ("log in", "sign in", "signin"), "log in": ("sign in", "login"), "sign in": ("log in", "login"),
	"signup": ("sign up", "register", "join", "create account"), "sign up": ("register", "join", "create account", "create new account"),
	"search": ("search",), "post": ("post", "publish", "share"), "publish": ("post", "share"), "next": ("continue", "proceed"),
	"close": ("dismiss",), "download": ("download", "save"),
}
FILLER = {"the", "a", "an", "this", "that", "on", "please", "option", "icon", "one"}


def _wanted(query: str) -> tuple[list[str], tuple[str, ...]]:
	words = plain(query).split()
	roles: tuple[str, ...] = ()
	while words and words[-1] in ROLE_WORDS:
		roles = ROLE_WORDS[words.pop()]
	name = " ".join(word for word in words if word not in FILLER)
	return [name, *SYNONYMS.get(name, ())] if name else [], roles


def score(element: dict, names: list[str], roles: tuple[str, ...]) -> float:
	label = plain(element.get("name", ""))
	role = element.get("role", "")
	if not names:  # "the search box" / "the button": only the kind was said
		return 0.5 if role in roles else 0.0
	best = 0.0
	for index, wanted in enumerate(names):
		words = set(wanted.split())
		if label == wanted:
			value = 1.0
		elif label.startswith(wanted + " ") or label.endswith(" " + wanted):
			value = 0.85
		elif words and words <= set(label.split()):
			value = 0.75
		elif len(wanted) >= 4 and wanted in label:
			value = 0.6
		else:
			value = 0.0
		best = max(best, value - (0.05 if index else 0.0))  # a synonym ranks just below the words actually said
	if not best:
		return 0.0
	if roles:
		best += 0.1 if role in roles else -0.2
	if element.get("disabled"):
		best -= 0.3
	if element.get("in_viewport"):
		best += 0.02
	if element.get("dialog"):
		best += 0.03  # an open dialog is what the user is looking at
	return best


def resolve(elements: list[dict], query: str) -> tuple[dict | None, list[dict]]:
	"""(the control meant, []) or (None, the look-alikes to ask about) or (None, [])."""
	names, roles = _wanted(query)
	ranked = sorted(((score(element, names, roles), element) for element in elements), key=lambda pair: -pair[0])
	ranked = [pair for pair in ranked if pair[0] >= 0.45]
	if not ranked:
		return None, []
	top = ranked[0][0]
	close = [element for value, element in ranked if top - value < 0.015]
	# Twins (the same link twice: a thumbnail and its title) are one choice, not a question.
	distinct: dict[tuple, dict] = {}
	for element in close:
		distinct.setdefault((plain(element.get("name", "")), element.get("role"), element.get("url", "")), element)
	choices = list(distinct.values())
	if len(choices) > 1:
		return None, choices[:5]
	return choices[0], []


RISKS = (
	("buy", re.compile(r"\b(buy|pay|purchase|place (the |your )?order|order now|checkout|check out|confirm (order|payment|purchase)|donate|transfer)\b|किन्नुहोस्|भुक्तानी", re.I)),
	("delete", re.compile(r"\b(delete|remove|discard|erase|clear all|deactivate|close (my )?account|empty (bin|trash|cart))\b|हटाउनुहोस्|मेटाउनुहोस्", re.I)),
	("send", re.compile(r"\b(send|submit|apply now|submit application|invite|book now|confirm booking|sign me up)\b|पठाउनुहोस्", re.I)),
	("agree", re.compile(r"\b(i agree|agree and|accept (the )?(terms|agreement|contract)|sign (the )?(contract|agreement))\b", re.I)),
	("account", re.compile(r"\b(change password|reset password|revoke|authori[sz]e|allow access|grant access|sign out|log out|turn (on|off) two)\b", re.I)),
)
PUBLISH = re.compile(r"^(post|publish|tweet|reply|comment|share)( now| post| all)?$|\bpublish\b|^पोस्ट गर", re.I)
HARMLESS = re.compile(r"^(next|continue|back|previous|search|go|sign ?in|log ?in|login|close|cancel|menu|more|ok|got it|reset filters?)\b", re.I)
RISKY_URL = re.compile(r"/(logout|log-out|signout|sign-out|delete|remove|unsubscribe|checkout|buy)\b", re.I)


def risk_of(element: dict, elements: list[dict]) -> str | None:
	"""What a click on this control would do that can't be taken back, or None for ordinary browsing."""
	name = element.get("name", "")
	role = element.get("role", "")
	if role in ("textbox", "searchbox", "combobox", "checkbox", "radio", "heading"):
		return None
	if role == "link" and RISKY_URL.search(element.get("url", "")):
		return "do"
	for kind, pattern in RISKS:
		if pattern.search(name):
			return kind
	written = any(e.get("role") in ("textbox", "searchbox") and not e.get("search") and e.get("value") for e in elements)
	if PUBLISH.search(name) and (written or element.get("submits")):
		return "publish"
	form = element.get("form") or {}
	if element.get("submits") and form.get("fields") and not form.get("search") and not HARMLESS.search(name):
		return "submit"
	return None


RISK_WORDS = {
	"buy": "This buys or pays for something.",
	"delete": "This deletes or removes something.",
	"send": "This sends something.",
	"agree": "This accepts an agreement.",
	"account": "This changes your account or signs you out.",
	"publish": "This publishes what's written.",
	"submit": "This submits the form.",
	"do": "This changes something on the site.",
}
