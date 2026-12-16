"""Local, zero-latency understanding of finalized utterances.

Control words ("stop", "pause", "continue") must never wait for a model, so they are recognised here first. Anything
this router cannot place is passed to Gemini when it is configured, and otherwise reported honestly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Said the way people interrupt: "please stop", "okay, stop", "no stop", "uh cancel that". The filler is only ever in front.
STOP = re.compile(r"^(?:(?:ok|okay|alright|uh|um|er|oh|no|please|hey|just|wait|yuna)[ ,]+)*(stop|cancel|abort|never ?mind|forget it|stop (it|that|everything))\b")
# "Enough" ends things too, but it can also answer a question ("is that enough?"), so only when nothing is being asked.
ENOUGH = re.compile(r"^(?:(?:ok|okay|alright|please)[ ,]+)?(?:that'?s |that is |that will be |it'?s )?enough(?: already| now| thanks)?$")
PAUSE = re.compile(r"^(?:(?:ok|okay|alright|please|hey|just|uh|um|er|yuna)[ ,]+)*(pause|hold on|wait|hang on|one (sec|second|moment))\b")
CONTINUE = re.compile(r"^(?:(?:ok|okay|alright|please|hey|just|uh|um|er|yuna)[ ,]+)*(continue|resume|go on|carry on|keep going|go ahead and continue)\b")
STATUS = re.compile(r"\b(what are you doing|what('s| is) happening|status|where are you)\b")
REPEAT = re.compile(r"\b(read that again|say that again|repeat( that)?|come again)\b")
READ_BACK = re.compile(r"\bread (the |my |it |this )?(application |form |answers |details )?(back|out)\b|\breview (it|the form|the application)\b")
APPROVE = re.compile(
	r"^(yes|yeah|yep|yup|confirm(ed)?|submit( it)?|(post|publish) it\b|go ahead|do it|approved?|send it|place (the )?order|that'?s right|correct"
	r"|हो(?=$|[\s,.!?।])|हुन्छ|ठिक छ|ठीक छ|गर्नुहोस्|पठाऊ|ho\b|huncha|hunchha|thik cha|thikai cha)"
)
DENY = re.compile(r"^(no|nope|don'?t|do not|not yet|deny|होइन|हैन|नगर|पर्दैन|hoina|haina|nagara|pardaina)")
# A list of "no" words always misses one ("yes... नपठाऊ"), so a yes counts only when the whole sentence is made of these.
YES_WORDS = frozenset(
	"yes yeah yep yup ok okay sure please yuna thanks thank you and now confirm confirmed submit post publish push commit send place go ahead do approve"
	" approved it this that s is right correct the form application order message"
	" हो हुन्छ ठिक ठीक छ गर्नुहोस् पठाऊ गर गर्नुस् गरिदेऊ ho huncha hunchha thik thikai cha gara".split()
)


def is_yes(text: str) -> bool:
	said = text.lower().strip()
	return bool(APPROVE.search(said)) and all(word in YES_WORDS for word in re.split(r"[\s,.!?।;:'’\"-]+", said) if word)


# Nepali stop words. "बन्द गर" is left out on purpose: it usually means "turn (the music) off", not "cancel the task".
STOP_NE = re.compile(r"^(रोक|रोक्नुहोस्|रोकिदेऊ|रोक्नु|पुग्यो|rok|roka|rokideu|pugyo|cancel गर)|^(ruk|ruka|rukau|ruknus|ruki)\b")
REMEMBER = re.compile(r"\bremember (this|that|how you did (it|that)|this workflow)\b|\bsave (this|that) (as a )?workflow\b")
RUN_WORKFLOW = re.compile(r"\b(run|use|do|repeat) (my |the )?(?P<name>.+?) workflow\b(?: (?:with|for|using) (?P<value>.+?))?[.!?]*$")
FILL = re.compile(
	r"\b(fill|complete|finish|do)\b.*\b(form|application|this|it)\b|\busing my\b.*\bprofile\b|\bhelp me (fill|complete|finish|with) (this|the|my)\b"
)
WHERE = re.compile(r"^(where('s| is| are| do i| can i)|show me where|how do i find|point (to|at)|find the)\b(?P<rest>.*)")
CORRECTION = re.compile(r"^(actually|change|switch|make (it|that)|set|choose|pick|select|use|instead)\b")
# Yuna's own voice and visibility. Separate from the task: muting her voice never cancels anything, and "stop" never
# mutes her. "Mute the sound/volume" is the system volume (the assistant's set_volume), not these.
SPEECH_MUTE = re.compile(
	r"^(?:(?:ok|okay|alright|please|hey|just|uh|um|yuna)[ ,]+)*(mute (yourself|yuna|your voice)|be quiet|quiet( please| now)?$|stop talking|stop speaking|shut up|hush|silence( please)?$"
	r"|don'?t (talk|speak)|चुप|चुप लाग|chup|chup laga)"
)
SPEECH_UNMUTE = re.compile(r"^(unmute( yourself| yuna)?$|speak again|talk again|you can (talk|speak)( again| now)?|start (talking|speaking) again)")
UI_SHADOW = re.compile(r"^(go (in|into|to) the shadows?|into the shadows?|shadows?$|become small|go small)")
UI_HIDE = re.compile(r"^(hide( yourself| yuna)?$|invisible$|go invisible|become invisible|disappear|vanish|लुक)")
UI_ARISE = re.compile(r"^(arise|rise|show yourself|appear|come back|come out|reveal yourself|देखा)")
DISMISS = re.compile(r"^(dismiss|close|hide|that'?s all|thanks?( you)?|thank you)\b")

# Wake phrases, checked locally on Whisper text. A greeting is required ("Hey/Eh Yuna"); bare "Yuna" is BARE_WAKE and
# opt-in. Whisper often merges the two words ("Hey Yayuna", "Ayayuna", "Heyuna"), so the merged spellings count too.
WAKE = re.compile(
	r"\b(?:(?:hey|hay|hi|eh|ay|a|ok|okay)[ ,.!-]*(?:ya)?(?:yuna|you na|yoona|juna|una|luna|yuuna)"
	r"|(?:a|e|ey|hey|hay)(?:ya)?(?:yuna|una))\b"
	r"|(?:ए|हे|एय|हाय)\s*(?:युना|यूना|उना)",  # "ए युना" when a multilingual model writes it in Devanagari
	re.I,
)
BARE_WAKE = re.compile(r"^\W*(yuna|yoona|you na)\b", re.I)


@dataclass
class Intent:
	kind: str
	text: str
	slots: dict[str, str] = field(default_factory=dict)


def segments(utterance: str) -> list[str]:
	"""'Computer Science. Actually, choose the spring intake.' -> ['Computer Science', 'Actually, choose the spring intake']"""
	text = utterance.strip()
	# Split only where the keyword starts a new clause: a trailing "…instead." stays with its sentence.
	text = re.sub(r"\s*[,;]?\s+\b(actually|instead|oh and|and also)\b(?=[ ,]+\w)", r". \1", text, flags=re.IGNORECASE)
	parts = [part.strip(" ,.!?") for part in re.split(r"(?<=[.!?])\s+", text)]
	return [part for part in parts if part]


def clean(text: str) -> str:
	return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .,!?।")


def strip_wake(text: str) -> str:
	text = text.strip()
	match = WAKE.match(text)
	if match:
		return text[match.end():].lstrip(" ,.!")
	return re.sub(r"^(hey|hi|eh|ok|okay|oi|ए|हे)?[ ,]*(yuna|una|juna|luna|युना)[ ,.!।]*", "", text, flags=re.IGNORECASE)


def classify(segment: str, *, question_pending: bool, approval_pending: bool) -> Intent:
	text = clean(strip_wake(segment))
	if not text:
		return Intent("empty", text)
	for pattern, kind in ((SPEECH_MUTE, "speech_mute"), (SPEECH_UNMUTE, "speech_unmute"), (UI_SHADOW, "ui_shadow"), (UI_HIDE, "ui_hide"), (UI_ARISE, "ui_arise")):
		if pattern.search(text):
			return Intent(kind, text)
	if STOP.search(text) or STOP_NE.search(text) or (ENOUGH.search(text) and not question_pending and not approval_pending):
		return Intent("stop", text)
	if PAUSE.search(text):
		return Intent("pause", text)
	if CONTINUE.search(text):
		return Intent("continue", text)
	if approval_pending and is_yes(text):
		return Intent("approve", text)
	if approval_pending and DENY.search(text):
		return Intent("deny", text)
	if STATUS.search(text):
		return Intent("status", text)
	if REPEAT.search(text):
		return Intent("repeat", text)
	if READ_BACK.search(text):
		return Intent("read_back", text)
	if REMEMBER.search(text):
		return Intent("remember", text)
	match = RUN_WORKFLOW.search(text)
	if match:
		slots = {"name": match.group("name"), "value": match.group("value") or ""}
		return Intent("run_workflow", text, own_words(slots, segment) if slots["value"] else slots)  # a song keeps its capitals
	if CORRECTION.search(text):
		return Intent("correction", text, own_words(parse_correction(text), segment))
	if question_pending:
		return Intent("answer", text, {"answer": clean_answer(segment)})
	if FILL.search(text):
		return Intent("fill", text)
	match = WHERE.search(text)
	if match:
		return Intent("where", text, {"query": re.sub(r"^(the|is|are|to|at)\s+", "", match.group("rest").strip())})
	if DISMISS.search(text):
		return Intent("dismiss", text)
	return Intent("open", text)


def clean_answer(segment: str) -> str:
	answer = strip_wake(segment).strip(" .,!?")
	answer = re.sub(r"^(it'?s|it is|my \w+( \w+)? is|i'?m|i am|i want|i'd like|the answer is|um+|uh+)\s+", "", answer, flags=re.IGNORECASE)
	return answer.strip(" .,!?")


def own_words(slots: dict[str, str], said: str) -> dict[str, str]:
	"""The value goes into a form, so it keeps the owner's capitals ("change my last name to Rai")."""
	said = re.sub(r"\s+", " ", said.replace("’", "'"))
	at = said.lower().rfind(slots["value"]) if slots.get("value") and len(said.lower()) == len(said) else -1
	return {**slots, "value": said[at : at + len(slots["value"])]} if at >= 0 else slots


def parse_correction(text: str) -> dict[str, str]:
	"""'change my budget to eight hundred' -> {field: budget, value: eight hundred}; 'choose the spring intake' -> {phrase}."""
	body = re.sub(r"^(actually|instead)[ ,]*", "", text).strip()
	match = re.match(r"^(change|switch|set|make|update)\s+(my |the |it |that )?(?P<field>.+?)\s+(to|as|into)\s+(?P<value>.+)$", body)
	if match:
		return {"field": match.group("field").strip(), "value": match.group("value").strip()}
	match = re.match(r"^(my |the )?(?P<field>.+?)\s+(is|should be)\s+(?P<value>.+)$", body)
	if match:
		return {"field": match.group("field").strip(), "value": match.group("value").strip()}
	body = re.sub(r"^(choose|pick|select|use|make it|go with)\s+(the\s+)?", "", body).strip()
	return {"phrase": body}


# While Yuna is reading aloud, these short phrases control the reading (they'd mean other things otherwise: "skip" is
# the next song, "pause" pauses a form task). "Stop" stays the general stop, which also ends reading.
READING_CONTROLS = [
	(re.compile(r"^(pause|pause reading|pause it|hold on|wait|one (sec|second|moment))$"), "pause"),
	(re.compile(r"^(continue|resume|go on|carry on|keep going|keep reading|continue reading|read on|go ahead)$"), "resume"),
	(re.compile(r"^(skip|skip (this|that|it)( paragraph| part| bit)?|next paragraph|next part|next)$"), "skip"),
	(re.compile(r"^(go back|back|previous paragraph|read that again|repeat that|say that again)$"), "back"),
	(re.compile(r"^(next chapter|skip (this|the) chapter|skip to the next chapter)$"), "next_chapter"),
	(re.compile(r"^(stop reading|that'?s enough( reading)?|enough reading)$"), "stop"),
	(re.compile(r"^(where are we|where am i|what chapter is this|which chapter)$"), "where"),
]


# The same idea while Yuna is scrolling a feed: short words steer the scrolling. "Stop" stays the general stop.
FEED_CONTROLS = [
	(re.compile(r"^(pause|pause (it|scrolling|there)|hold on|wait|one (sec|second|moment)|पज( गर)?|pause गर|पर्ख|parkha)$"), "pause"),
	(re.compile(r"^(continue|resume|go on|carry on|keep going|keep scrolling|resume scrolling|चलाऊ|अगाडि बढ)$"), "resume"),
	(re.compile(r"^((go |scroll |a bit |little )?faster|speed (it )?up|quicker|(अलि )?छिटो( गर)?|ali chito( gara)?|chito( gara)?)$"), "faster"),
	(re.compile(r"^((go |scroll |a bit |little )?slower|slow (it )?down|(अलि )?(ढिलो|बिस्तारै)( गर)?|ali (dhilo|bistarai)( gara)?)$"), "slower"),
	(re.compile(r"^(next( (video|short|one))?|skip( (this|it))?|अर्को( (video|भिडियो))?|arko( video)?)$"), "next"),
	(re.compile(r"^(previous( (video|short|one))?|go back|back|अघिल्लो( (video|भिडियो))?)$"), "previous"),
	(re.compile(r"^(stop scrolling|that'?s enough scrolling)$"), "stop"),
]


def feed_control(segment: str) -> str | None:
	text = clean(strip_wake(segment))
	for pattern, action in FEED_CONTROLS:
		if pattern.search(text):
			return action
	return None


def reading_control(segment: str) -> str | None:
	text = clean(strip_wake(segment))
	for pattern, action in READING_CONTROLS:
		if pattern.search(text):
			return action
	return None
