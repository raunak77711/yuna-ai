"""Model-free phrases for operating pages, the screen and the camera, in English, Nepali and mixed speech. They are
tried before the older routes (assistant.PATTERNS). Words the user wants typed or posted keep their original capitals
(see restore_case)."""

from __future__ import annotations

import re

from .semantics import ORDINAL, ordinal
from .web import site_url
from . import magnify, messages, music, options, organizer, timers, writing, extras, zoom

NOUN = r"(?: (?:one|video|result|post|article|link|story|item|short|भिडियो|भिडिओ))?"
NE_ORDINAL = r"(?P<n>पहिलो|दोस्रो|तेस्रो|चौथो|पाँचौं|पाँचौ|अन्तिम|pahilo|dosro|doshro|tesro|chautho|panchau)"
PLATFORM = r"(?P<p>linked ?in|x|twitter)"
FILE_WORDS = r"(?P<k>photo|picture|image|pdf|document|presentation|spreadsheet|invoice|video|screenshot|file)"
# Arguments that are the user's own words and must keep their capitals.
VERBATIM_ARGS = ("text", "query", "field", "name", "question", "task", "to", "on")


def _platform(value: str | None) -> str:
	return (value or "").replace(" ", "").replace("twitter", "x")


def _screenshot(m: re.Match) -> tuple[str, dict]:
	said = m.string
	if re.search(r"(full|whole|entire)[- ]page|page.*(full|whole|entire)", said):
		return "take_screenshot", {"target": "full_page"}
	if re.search(r"\b(web ?page|this page|the page)\b", said):
		return "take_screenshot", {"target": "page"}
	if re.search(r"\b(window|app)\b", said):
		return "take_screenshot", {"target": "window"}
	if re.search(r"\b(part|region|area|crop)\b", said):
		return "take_screenshot", {"target": "region"}
	return "take_screenshot", {}


IT = r"(?: (?:it|this|that|here))?"
BROWSER = r"(?:my |the )?(?P<b>firefox|google chrome|chrome|microsoft edge|edge|vivaldi|opera|brave|yuna browser|(?:default |own |normal |usual )?browser)"


def _named_browser(m: re.Match) -> tuple[str, dict] | None:
	site = m.group("s").strip()
	if site_url(site) is None:
		return None  # an app or a file, not a website
	browser = (m.groupdict().get("b") or "").strip()
	return "open_website", {"site": site, **({"browser": browser} if browser else {}), **({"background": True} if "background" in m.string else {})}


# not windows: closing these means something else, and "shut down the computer" must never reach a close
NOT_A_WINDOW = re.compile(r"^(?:down\b.*|up|computer|pc|laptop|system|windows 11|yuna|yourself|card|eyes|mouth|door|tabs?|full ?screen|camera|webcam|file|menu|.*\b(?:account|deal|case|order|ticket|issue|card) ?)$")


def close_target(words: str) -> tuple[str, dict] | None:
	bare = re.sub(r"^(?:(?:the|my|this|that) )+", "", words.strip())
	return None if NOT_A_WINDOW.match(bare) else ("close_window", {"target": bare})


def _keys(name: str):
	return lambda m: ("shortcut", {"name": name})


WIDGET_ROUTES = [
	(re.compile(r"^(?P<v>show|open|bring up|hide|close|remove)(?: me)? (?:the |my )?(?:today )?widgets?$"), lambda m: ("widget", {"show": m.group("v") in ("show", "open", "bring up")})),
]
PATTERNS: list[tuple[re.Pattern, object]] = [
	*timers.ROUTES,
	*options.ROUTES,
	*messages.ROUTES,
	*music.ROUTES,
	*organizer.ROUTES,
	*magnify.ROUTES,
	*zoom.ROUTES,
	*extras.ROUTES,
	*writing.CODE_ROUTES,
	*WIDGET_ROUTES,
	# the user's own words, typed where the cursor is ("Type: close the window." types it)
	(re.compile(r"^(?:type|dictate)(?: this| the following)?(?::|,| -)? (?P<text>(?!.+ (?:in|into|in to) (?:the |my )?[\w ]+(?: box| field| bar)?$).+)$|^(?:type|dictate)(?: this)?: ?(?P<text2>.+)$"), lambda m: ("type_text", {"text": m.group("text") or m.group("text2")})),
	(re.compile(r"^(?:remember|save|keep) (?:my|these|those|the) (?:answers|details)(?: for next time)?$"), lambda m: ("remember_answers", {})),
	# everyday keys
	(re.compile(rf"^undo{IT}$"), _keys("undo")), (re.compile(rf"^redo{IT}$"), _keys("redo")), (re.compile(rf"^copy{IT}$"), _keys("copy")), (re.compile(r"^cut(?: it| this| that)?$"), _keys("cut")), (re.compile(rf"^paste{IT}$"), _keys("paste")),
	(re.compile(r"^select (?:all|everything)(?: of it| the text)?$"), _keys("select_all")), (re.compile(r"^(?:press save|save (?:this|the|my) (?:file|document|work|page))$"), _keys("save")),
	(re.compile(r"^(?:open )?(?:a )?new tab$"), _keys("new_tab")), (re.compile(r"^(?:go to )?(?:the )?next tab$"), _keys("next_tab")), (re.compile(r"^(?:go to )?(?:the )?previous tab$"), _keys("previous_tab")),
	(re.compile(r"^(?:reopen|bring back) (?:the |that )?(?:last |closed )?tab$"), _keys("reopen_tab")), (re.compile(r"^(?:refresh|reload)(?: (?:it|this|the|this page|the page))?$"), _keys("refresh")),
	(re.compile(r"^zoom in$|^make (?:it|this|the text) bigger$"), _keys("zoom_in")), (re.compile(r"^zoom out$|^make (?:it|this|the text) smaller$"), _keys("zoom_out")), (re.compile(r"^(?:reset|normal) zoom$"), _keys("zoom_reset")),
	(re.compile(r"^(?:go |enter |exit |leave |toggle )?full ?screen$"), _keys("full_screen")), (re.compile(r"^show (?:me )?(?:the|my) desktop$"), _keys("show_desktop")), (re.compile(r"^(?:open |show )?task view$"), _keys("task_view")),
	(re.compile(r"^open (?:the )?start(?: menu)?$"), _keys("start_menu")), (re.compile(r"^(?:delete|remove) (?:the )?(?:last|previous) word$"), _keys("delete_word")),
	(re.compile(r"^(?:snap|put|move) (?:it|this|this window|the window)(?: (?:to|on) the)? left(?: half| side)?$"), _keys("snap_left")), (re.compile(r"^(?:snap|put|move) (?:it|this|this window|the window)(?: (?:to|on) the)? right(?: half| side)?$"), _keys("snap_right")),
	# the mouse
	(re.compile(r"^(?P<a>right|double)[- ]click(?: on)?(?: the)? (?P<name>.+)$"), lambda m: ("mouse", {"action": f"{m.group('a')}_click", "name": m.group("name")})),
	(re.compile(r"^(?:move|put|point) the (?:mouse|cursor|pointer) (?:to|on|over|at)(?: the)? (?P<name>.+)$"), lambda m: ("mouse", {"action": "move", "name": m.group("name")})),
	# windows and browsers
	(re.compile(r"^(?:what|which)(?: windows| apps| programs)?(?:'s| is| are| do i have) open$|^what(?:'s| is) open(?: right now)?$|^(?:list|read)(?: me)? (?:my |the )?(?:open )?windows$|^(?:what|which) (?:window|app) (?:is this|am i in)$"), lambda m: ("list_windows", {})),
	(re.compile(rf"^(?:open|go to) (?P<s>.+?) (?:in|with|using) {BROWSER}(?: in the background)?$"), _named_browser),
	(re.compile(r"^open (?P<s>.+?) in the background$"), _named_browser),
	(re.compile(rf"^(?:always )?(?:open (?:websites|links|web pages|everything) in|use) {BROWSER}(?: for (?:websites|browsing|the web|everything))?$"), lambda m: ("set_browser", {"which": m.group("b")})),
	# saved sign-ins (the password is typed into Windows, never said)
	(re.compile(r"^(?:save|remember|store|add) (?:my |a |this )?(?:sign ?-?in|log ?-?in|password|account)(?: details)?(?: (?:for|to|on) (?P<site>.+?))?(?: as (?:my )?(?P<nickname>[\w ]+?)(?: account)?)?$"), lambda m: ("save_account", {k: v for k, v in (("site", m.group("site")), ("nickname", m.group("nickname"))) if v})),
	(re.compile(r"^(?:what|which|list)(?: my)? (?:saved )?(?:sign ?-?ins|log ?-?ins|accounts|passwords)(?: (?:do (?:you|i) have|are)(?: saved)?)?$"), lambda m: ("list_accounts", {})),
	(re.compile(r"^(?:forget|delete|remove) my (?:saved )?(?:sign ?-?in|log ?-?in|password|account)(?: (?:for|on) (?P<site>.+))?$"), lambda m: ("forget_account", {"site": m.group("site")} if m.group("site") else {})),
	(re.compile(r"^(?:this is|call this) (?:my )?(?P<nickname>[\w ]+?) account$"), lambda m: ("name_account", {"nickname": m.group("nickname")})),
	(re.compile(r"^(?:sign|log) ?(?:me )?in(?: (?:to|on) (?P<s>[\w .-]+?))? (?:as|with|using)(?: my)? (?P<acc>[\w .@+-]+?)(?: account)?$"), lambda m: ("sign_in", {"site": m.group("s") or "", "account": m.group("acc")})),
	# screenshots
	(re.compile(r"^(?:take|grab|capture)(?: me)?(?: a| an)?(?: full[- ]page| whole[- ]page| entire[- ]page)? ?screen ?shot\b.*|^screenshot\b.*|screenshot (?:लेऊ|लिनु|खिच|leu|khich).*"), _screenshot),
	# camera
	(re.compile(r"^(?:open|start|turn on)(?: the| my)? (?:camera|webcam)$|^(?:camera|क्यामेरा) (?:खोल|खोलिदेऊ|khola|kholdeu|on गर)$"), lambda m: ("camera", {"action": "open"})),
	(re.compile(r"^(?:take|click|capture|snap)(?: a| the| my)? (?:photo|picture|selfie)$|^(?:मेरो )?(?:photo|फोटो) (?:खिच|खिचिदेऊ|khich|khicha)$"), lambda m: ("camera", {"action": "capture"})),
	(re.compile(r"^retake(?: it| the photo| the picture)?$|^(?:फेरि )(?:photo|फोटो) (?:खिच|khich)$"), lambda m: ("camera", {"action": "retake"})),
	(re.compile(r"^save (?:the )?(?:photo|picture)$"), lambda m: ("camera", {"action": "save"})),
	(re.compile(r"^(?:close|turn off|switch off)(?: the| my)? (?:camera|webcam)$|^(?:camera|क्यामेरा) (?:बन्द गर|banda gara)$"), lambda m: ("camera", {"action": "close"})),
	# the screen
	(re.compile(r"^(?:start|begin) (?:screen ?shar\w*|sharing (?:my )?screen|watching (?:my )?screen)(?: of (?P<t>.+))?$|^share (?:my )?screen(?: with (?:you|yuna))?$|^(?:watch|look at) my (?P<t2>screen|.+? window)$"), lambda m: ("screen_share", {"action": "start", "target": m.group("t") or m.group("t2") or ""})),
	(re.compile(r"^pause (?:screen ?shar\w*|sharing|watching)(?: my screen)?$"), lambda m: ("screen_share", {"action": "pause"})),
	(re.compile(r"^(?:resume|continue) (?:screen ?shar\w*|sharing|watching)(?: my screen)?$"), lambda m: ("screen_share", {"action": "resume"})),
	(re.compile(r"^(?:end|disable|turn off) (?:screen ?shar\w*|sharing|watching)(?: my screen)?$"), lambda m: ("screen_share", {"action": "stop"})),
	(re.compile(r"^what(?:'s| is) on (?:my|the) screen$|^what do you see(?: on (?:my|the) screen)?$|^(?:explain|describe|read) (?:this|the|my) screen$|^(?:मेरो )?(?:screen|स्क्रिन)(?: मा| ma)? (?:के|ke) (?:छ|cha|chha)$"), lambda m: ("describe_screen", {})),
	(re.compile(r"^(?:explain|what(?:'s| is)) (?:this|the|that) (?:error|warning)(?: message)?$|^what should i do(?: next| now| here)?$|^अब (?:के|ke) गर्ने$"), lambda m: ("describe_screen", {"question": m.string})),
	# signing in
	(re.compile(r"^(?:help me )?(?:sign|log) ?(?:me )?in(?: (?:to|on) (?P<s>[\w .-]+))?$|^(?:मलाई )?(?:sign|log) ?in (?:गर|गरिदेऊ|gara)$"), lambda m: ("sign_in", {"site": m.group("s") or ""})),
	# publishing (always shown and approved first)
	(re.compile(r"^(?:improve|enhance|polish)(?: the| my| this)? (?:post|draft)$|^make (?:the|my) (?:post|draft) better$"), lambda m: ("improve_post", {})),
	(re.compile(r"^send (?:the|my|that|this) (?:e-?mail|mail)(?: draft)?(?: now)?$"), lambda m: ("send_email_draft", {})),
	(re.compile(r"^(?:post|tweet) (?P<text>(?!it\b|this\b|that\b|the\b).{1,200}?) (?:on|to) (?P<p>x|twitter|linkedin)$"), lambda m: ("publish_post", {"platform": "linkedin" if m.group("p") == "linkedin" else "x", "text": m.group("text")})),
	(re.compile(rf"^(?:post|publish|share)(?: this| a post| an update)? (?:on|to) {PLATFORM}(?: saying| that says|:|,)? (?P<text>.+)$"), lambda m: ("publish_post", {"platform": _platform(m.group("p")), "text": m.group("text")})),
	(re.compile(rf"^(?:post|publish) (?:it|the post|that|this post|the draft)(?: (?:on|to) {PLATFORM})?$"), lambda m: ("publish_post", {"platform": _platform(m.group("p"))})),
	(re.compile(r"^(?:post|publish) this(?: here)?: ?(?P<text>.+)$"), lambda m: ("publish_post", {"text": m.group("text")})),
	# attaching files
	(re.compile(r"^(?:upload|attach)(?: the)? (?:number |file number )(?P<n>\w+)$"), lambda m: ("upload_file", {"number": ordinal(m.group("n")) or 1})),
	(re.compile(r"^(?:upload|attach) (?:it|that|that file|this file)$"), lambda m: ("upload_file", {"number": 1})),
	(re.compile(rf"^(?:upload|attach)(?: my| the| a)?(?: latest| newest| most recent| last)? {FILE_WORDS}(?: (?:called|named) (?P<query>.+))?$"), lambda m: ("upload_file", {"kind": m.group("k") if m.group("k") != "file" else "", "query": m.group("query") or ""})),
	(re.compile(rf"^(?:मेरो |mero )?(?:latest |पछिल्लो |नयाँ |naya )?{FILE_WORDS.replace('file)', 'file|फोटो|फाइल)')} (?:upload|attach|अपलोड) (?:गर|गरिदेऊ|गर्नुहोस्|gara|garideu)$"), lambda m: ("upload_file", {"kind": {"फोटो": "photo", "फाइल": "", "file": ""}.get(m.group("k"), m.group("k"))})),
	(re.compile(r"^(?:upload|attach) (?P<query>.{2,60})$"), lambda m: ("upload_file", {"query": m.group("query")})),
	# scrolling a feed
	(re.compile(r"^(?:keep|start) (?:auto[- ]?)?scrolling(?: down| through.*| shorts| videos)?$|^(?:keep|start) scroll(?: down)?$|^auto[- ]?scroll$|^(?:लगातार )?scroll (?:गर्दै (?:गर|बस)|gardai (?:gara|basa)|गरिरह)$"), lambda m: ("keep_scrolling", {})),
	(re.compile(r"^(?:अलि |ali )?(?:तल|तलतिर|tala|tal) (?:scroll|स्क्रोल)(?: गर| gara)?$|^(?:scroll|स्क्रोल) (?:तल|tala)(?: गर| gara)?$"), lambda m: ("scroll_page", {"direction": "down"})),
	(re.compile(r"^(?:अलि |ali )?(?:माथि|mathi) (?:scroll|स्क्रोल)(?: गर| gara)?$|^(?:scroll|स्क्रोल) (?:माथि|mathi)(?: गर| gara)?$"), lambda m: ("scroll_page", {"direction": "up"})),
	# what's on the page
	(re.compile(r"^(?:यो|yo|यस) (?:page|पेज|site|साइट|website)(?: मा| ma)? (?:के|ke)(?:-के)? (?:छ|cha|chha|x)$"), lambda m: ("describe_page", {})),
	(re.compile(r"^(?:what(?:'s| are)? (?:the )?(?:videos|results|posts|articles|headlines|stories)(?: (?:are )?(?:here|there|on (?:this|the) (?:page|screen)))?|what videos (?:are )?(?:here|there|on (?:this|the) page)|(?:read|list|tell me)(?: me)?(?: the| some)? (?:videos|results|posts|articles|headlines|stories|video titles|titles)(?: (?:on|from) (?:this|the) page)?|(?:video|भिडियो)(?:हरू)? (?:पढ|सुनाऊ|padha|sunau)(?: न)?)$"), lambda m: ("list_content", {})),
	(re.compile(r"^(?:read|show|tell me)(?: me)? (?:the )?(?:next|more)(?: few)?(?: videos| results| posts| articles| headlines| ones| items)?$|^(?:अरू|aru) (?:video|भिडियो)?(?:हरू)? ?(?:पढ|सुनाऊ|padha|sunau)$"), lambda m: ("list_content", {"more": True})),
	(re.compile(rf"^(?:tell me (?:more )?about|what(?:'s| is) (?:in )?|describe)(?: the)? (?P<n>{ORDINAL}){NOUN}$"), lambda m: ("item_details", {"number": ordinal(m.group("n"))})),
	(re.compile(rf"^(?:open|play|watch|show|click)(?: me)?(?: on)?(?: the)? (?:number )?(?P<n>{ORDINAL}){NOUN}$"), lambda m: ("open_item", {"number": ordinal(m.group("n"))})),
	(re.compile(rf"^(?:the )?(?P<n>{ORDINAL}) one$"), lambda m: ("open_item", {"number": ordinal(m.group("n"))})),
	(re.compile(rf"^(?:त्यो |tyo )?{NE_ORDINAL}(?: (?:video|भिडियो|भिडिओ|result|one|post|wala|वाला))? (?:खोल|खोलिदेऊ|खोल्नुहोस्|khola|khol|kholdeu|चलाऊ|बजाऊ|open गर)$"), lambda m: ("open_item", {"number": ordinal(m.group("n"))})),
	(re.compile(r"^(?:open|play|watch) (?:it|that one|that video)$"), lambda m: ("open_item", {"number": 0})),
	(re.compile(r"^what(?:'s| is) (?:this|the) (?:video|short|reel|clip)(?: (?:about|saying))?$|^what is (?:this|the) (?:creator|person|guy) (?:talking about|saying)$|^(?:summari[sz]e|tell me about) (?:this|the) (?:video|short|reel|clip)$|^who (?:made|created|posted|uploaded) (?:this|it)(?: video| one)?$|^(?:यो|yo) (?:video|भिडियो)(?: मा)? (?:के|ke)(?: को)? (?:बारे(?:मा)?|bare(?:ma)?|हो|ho|छ|cha)(?: हो| ho)?$"), lambda m: ("describe_video", {"question": m.string})),
	(re.compile(r"^(?:go back|back|previous page)(?: a page| one page| to the (?:last|previous) page)?$|^(?:पछाडि|pachadi)(?: जाऊ| jau| फर्क| farka)?$"), lambda m: ("go_back", {})),
	(re.compile(r"^where am i(?: now)?$|^what page (?:is this|am i on)$|^what(?:'s| is) (?:focused|selected)$|^(?:म )?(?:कहाँ|kaha) (?:छु|chu|chhu)$"), lambda m: ("where_am_i", {})),
	(re.compile(r"^(?:what|which|read|list)(?: me)?(?: the)? (?P<k>buttons|links|headings|fields)(?: (?:are )?(?:there|here|on (?:this|the) page))?$"), lambda m: ("list_elements", {"kind": m.group("k")})),
	# acting on the page
	(re.compile(r"^(?:press|hit) (?P<k>enter|tab|escape|space|arrow down|arrow up|page down|page up|shift tab)(?: key)?$"), lambda m: ("press_key", {"key": m.group("k").replace(" ", "_")})),
	(re.compile(r"^(?:click|press|tap|hit|select)(?: on)?(?: the)? (?P<name>.+)$"), lambda m: ("click_element", {"name": m.group("name")})),
	(re.compile(r"^(?P<name>.+?) (?:थिच|थिचिदेऊ|thich|thicha|click गर)$"), lambda m: ("click_element", {"name": m.group("name")})),
	(re.compile(r"^(?:type|enter) (?P<text>.+?) (?:in|into|in to)(?: the| my)? (?P<field>.+?)(?: box| field| bar)?$"), lambda m: ("type_into", {"text": m.group("text"), "field": m.group("field") + (" box" if m.group("field") == "search" else "")})),
	(re.compile(r"^(?:search|look) (?:on )?youtube (?:for )?(?P<query>.+)$|^youtube (?:मा|ma) (?P<q2>.+?) (?:खोज|khoj|search गर)$"), lambda m: ("search_youtube", {"query": m.group("query") or m.group("q2")})),
	(re.compile(r"^(?:search|search for|look for) (?P<query>.+?) (?:here|(?:on|in) (?:this|the) (?:site|website))$"), lambda m: ("search_here", {"query": m.group("query")})),
	# website permissions
	(re.compile(r"^(?:forget|remove|revoke)(?: the| my| your)? permission (?:for|on) (?P<s>.+)$"), lambda m: ("forget_site", {"site": m.group("s")})),
	(re.compile(r"^(?:which|what) (?:sites|websites) (?:can|may) you (?:use|act on|click on|access)$"), lambda m: ("list_sites", {})),
]


def restore_case(args: dict, original: str, match: re.Match | None = None) -> dict:
	"""Routes match lowercased text; give the user's own words back their capitals."""
	original = re.sub(r"\s+", " ", original)
	lowered = original.lower().replace("’", "'")
	if len(lowered) != len(original):
		return args  # a character changed length when lowercased: keep what was matched
	offset = lowered.find(match.string) if match else -1
	out = dict(args)
	for key in VERBATIM_ARGS:
		value = out.get(key)
		if isinstance(value, str) and value:
			at = lowered.rfind(value)
			if offset >= 0 and key in match.re.groupindex and match.group(key) == value:
				at = offset + match.start(key)  # exactly where it was said, however often it appears elsewhere
			if at >= 0:
				end = at + len(value)
				# Keep the sentence's own closing mark on words that will be typed or posted.
				if key == "text" and original[end:].strip() in (".", "!", "?", "।"):
					end = len(original)
				out[key] = original[at:end].strip()
	return out
