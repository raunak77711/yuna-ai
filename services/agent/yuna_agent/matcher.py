"""Deterministic field understanding: which profile fact a field wants, and how to express a value in that field.

This is the zero-latency path. Gemini is consulted only for fields this cannot place (see controller), and then it is
sent labels and profile key names, never profile values.
"""

from __future__ import annotations

import re
from datetime import date
from dataclasses import dataclass
from difflib import SequenceMatcher

from .contracts import FieldKind, FieldOption, ObservedField

PROFILE_SYNONYMS: dict[str, list[str]] = {
	"first_name": ["first name", "given name", "forename", "first names"],
	"last_name": ["last name", "family name", "surname"],
	"full_name": ["full name", "name", "legal name", "your full name"],
	"email": ["email", "e mail", "email address", "e mail address"],
	"phone": ["phone", "phone number", "mobile", "mobile number", "telephone", "contact number"],
	"date_of_birth": ["date of birth", "birth date", "dob", "birthday"],
	"address_line": ["address", "street address", "address line 1", "street"],
	"city": ["city", "town", "city town", "town city"],
	"postal_code": ["postal code", "postcode", "zip", "zip code"],
	"country": ["country", "country of residence", "residence country"],
	"nationality": ["nationality", "citizenship", "country of citizenship"],
	"high_school": ["high school", "secondary school", "school name", "previous school", "school"],
	"graduation_year": ["graduation year", "year of graduation", "year graduated", "expected graduation year"],
	"gpa": ["gpa", "grade point average", "cumulative gpa"],
	"english_test": ["english proficiency test", "english test", "english language test"],
	"intake_preference": ["intake", "start term", "starting term", "term", "semester", "preferred intake", "entry term"],
	"program_level": ["program level", "degree level", "level of study", "study level"],
}

# Labels about someone other than the applicant: never fill these from the applicant's own profile.
OTHER_PERSON = re.compile(r"\b(emergency|parent|guardian|referee|reference|recommender|employer|spouse|sibling|contact person)\b")
CONSENT = re.compile(r"\b(i confirm|i declare|i agree|i certify|i accept|accurate|declaration|terms|consent)\b")
STOPWORDS = {"your", "the", "a", "an", "of", "please", "enter", "select", "optional", "required", "current", "my"}


def normalize(text: str) -> str:
	text = text.lower().replace("e-mail", "e mail")
	text = re.sub(r"\(.*?\)", " ", text)
	text = re.sub(r"[^a-z0-9 ]+", " ", text)
	return " ".join(word for word in text.split() if word not in STOPWORDS)


def words(text: str) -> set[str]:
	return set(normalize(text).split())


@dataclass
class Placement:
	profile_key: str | None
	confidence: float
	consent: bool = False
	reason: str = ""


def place_field(field: ObservedField, hints: dict[str, str] | None = None) -> Placement:
	"""Which profile key this field asks for. hints: label -> profile key learned from a saved workflow."""
	label = normalize(field.label or field.name)
	if field.kind == FieldKind.checkbox and CONSENT.search(field.label.lower()):
		return Placement(None, 1.0, consent=True, reason="declaration: confirmed only with your approval")
	if OTHER_PERSON.search(field.label.lower()):
		return Placement(None, 1.0, reason="asks about someone else")
	if hints and label in hints:
		return Placement(hints[label], 0.95, reason="saved workflow")
	if not label:
		return Placement(None, 0.0)
	best_key, best_score = None, 0.0
	label_words = set(label.split())
	for key, synonyms in PROFILE_SYNONYMS.items():
		for synonym in synonyms:
			if label == synonym:
				score = 1.0
			elif re.search(rf"\b{re.escape(synonym)}\b", label) and len(synonym) > 4:
				score = 0.8 + min(len(synonym) / 100, 0.1)
			else:
				synonym_words = set(synonym.split())
				overlap = len(label_words & synonym_words) / max(len(label_words | synonym_words), 1)
				score = 0.6 * overlap if overlap >= 0.5 else 0.0
			if score > best_score:
				best_key, best_score = key, score
	# "Name" alone is ambiguous on a form that also has first/last name fields; leave it to a question.
	if best_score < 0.6:
		return Placement(None, best_score)
	return Placement(best_key, best_score)


def option_score(query: str, option: FieldOption) -> float:
	query_norm, label_norm = normalize(query), normalize(option.label)
	if not query_norm or not label_norm:
		return 0.0
	if query_norm == label_norm:
		return 1.0
	if re.search(rf"\b{re.escape(query_norm)}\b", label_norm) or re.search(rf"\b{re.escape(label_norm)}\b", query_norm):
		return 0.85
	query_words, label_words = set(query_norm.split()), set(label_norm.split())
	overlap = len(query_words & label_words) / max(len(label_words), 1)
	ratio = SequenceMatcher(None, query_norm, label_norm).ratio()
	return max(overlap * 0.8, ratio * 0.7)


def best_option(query: str, options: list[FieldOption]) -> tuple[FieldOption | None, float, bool]:
	"""The option a spoken or stored value means. Returns (option, score, ambiguous)."""
	scored = sorted(((option_score(query, option), option) for option in options), key=lambda pair: -pair[0])
	if not scored or scored[0][0] < 0.55:
		return None, scored[0][0] if scored else 0.0, False
	ambiguous = len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.05 and scored[0][0] < 1.0
	return scored[0][1], scored[0][0], ambiguous


DATE_FORMATS = {
	"dd/mm/yyyy": "{d}/{m}/{y}",
	"mm/dd/yyyy": "{m}/{d}/{y}",
	"yyyy-mm-dd": "{y}-{m}-{d}",
	"dd-mm-yyyy": "{d}-{m}-{y}",
}


MONTHS = {name: n for n, names in enumerate(("jan january", "feb february", "mar march", "apr april", "may", "jun june", "jul july", "aug august", "sep sept september", "oct october", "nov november", "dec december"), 1) for name in names.split()}
SPOKEN_DIGITS = {"zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "plus": "+"}


def spoken_date(text: str, day_first: bool | None = None) -> str | None:
	"""'4 March 2006', 'March 4th, 2006', '25/3/2006' -> '2006-03-04'. None if it isn't a date or could be read two ways."""
	said = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", text.lower()).replace(",", " ")
	said = re.sub(r"\b(?:the|of)\b", " ", said)
	names = "|".join(sorted(MONTHS, key=len, reverse=True))
	if m := re.search(rf"\b(\d{{1,2}}) *({names})\b\.? *(\d{{4}})\b", said):
		day, month, year = int(m.group(1)), MONTHS[m.group(2)], int(m.group(3))
	elif m := re.search(rf"\b({names})\b\.? *(\d{{1,2}}) +(\d{{4}})\b", said):
		day, month, year = int(m.group(2)), MONTHS[m.group(1)], int(m.group(3))
	elif m := re.search(r"\b(\d{4})[-/. ](\d{1,2})[-/. ](\d{1,2})\b", said):
		year, month, day = (int(g) for g in m.groups())
	elif m := re.search(r"\b(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})\b", said):
		first, second, year = (int(g) for g in m.groups())
		if first <= 12 and second <= 12 and first != second and day_first is None:
			return None
		day, month = (first, second) if first > 12 or (second <= 12 and day_first is not False) else (second, first)
	else:
		return None
	try:
		return date(year, month, day).isoformat()
	except ValueError:
		return None


def tidy_answer(field: ObservedField, answer: str) -> str:
	"""A spoken answer as it belongs in this field: 'asha dot rai at example dot com', 'nine eight zero…', '4 March 2006'."""
	label = f"{field.label} {field.hint} {field.placeholder}".lower()
	if field.kind == FieldKind.email or re.search(r"\be-?mail\b", field.label.lower()):
		if "@" in answer and " " not in answer.strip():
			return answer.strip()
		said = re.sub(r"\s+(?:at|at the rate)\s+", "@", f" {answer.strip()} ", count=1)
		for word, mark in (("dot", "."), ("underscore", "_"), ("dash", "-"), ("hyphen", "-"), ("plus", "+")):
			said = re.sub(rf"\s+{word}\s+", mark, said, flags=re.I)
		said = re.sub(r"\s+", "", said)
		return said.lower() if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", said) else answer
	if field.kind == FieldKind.tel:
		parts = [SPOKEN_DIGITS.get(w, w) for w in re.split(r"[\s-]+", answer.lower().strip())]
		if len(parts) > 3 and all(re.fullmatch(r"\+?\d*", p) for p in parts):
			return "".join(parts)
	if field.kind == FieldKind.date or re.search(r"\b(date|birthday|dob)\b", label):
		day_first = True if "dd/mm" in label or "dd-mm" in label else False if "mm/dd" in label or "mm-dd" in label else None
		return spoken_date(answer, day_first) or answer
	return answer


def express_value(field: ObservedField, value: str) -> tuple[str | None, str]:
	"""How value should be entered in this field: (entry, problem). entry is an option label for choices."""
	if field.kind in (FieldKind.select, FieldKind.radio):
		option, _score, ambiguous = best_option(value, field.options)
		if option is None:
			return None, f"none of the choices match {value!r}"
		if ambiguous:
			return None, f"{value!r} matches more than one choice"
		return option.label, ""
	if field.kind == FieldKind.date:
		return (value, "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else (None, "date not in a known format")
	looks_like_date = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
	if looks_like_date:
		year, month, day = looks_like_date.groups()
		hint = (field.placeholder + " " + field.hint + " " + field.label).lower().replace(" ", "")
		for pattern, template in DATE_FORMATS.items():
			if pattern in hint:
				return template.format(d=day, m=month, y=year), ""
		return None, "the date format isn't shown on the page"
	return value, ""


def option_for_label(field: ObservedField, option_label: str) -> FieldOption | None:
	return next((option for option in field.options if option.label == option_label), None)
