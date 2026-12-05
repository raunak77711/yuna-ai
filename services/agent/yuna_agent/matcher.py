"""Deterministic field understanding: which profile fact a field wants, and how to express a value in that field.

This is the zero-latency path. Gemini is consulted only for fields this cannot place (see controller), and then it is
sent labels and profile key names, never profile values.
"""

from __future__ import annotations

import re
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
