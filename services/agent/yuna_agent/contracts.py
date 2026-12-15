"""Typed contracts shared by the controller, adapters and the desktop shell (mirrored in apps/desktop/src/shared/contracts.ts).

Every message crossing a process boundary is validated against one of these models.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def new_id(prefix: str) -> str:
	return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now_ms() -> int:
	return int(time.time() * 1000)


class TaskStatus(str, Enum):
	running = "running"
	needs_input = "needs_input"
	needs_approval = "needs_approval"
	paused = "paused"
	completed = "completed"
	partially_completed = "partially_completed"
	blocked = "blocked"
	cancelled = "cancelled"
	failed = "failed"
	outcome_unknown = "outcome_unknown"


TERMINAL_STATUSES = {
	TaskStatus.completed,
	TaskStatus.partially_completed,
	TaskStatus.cancelled,
	TaskStatus.failed,
	TaskStatus.outcome_unknown,
}


class Rect(BaseModel):
	x: float
	y: float
	width: float
	height: float


class PageMetrics(BaseModel):
	"""Everything the desktop shell needs to map viewport CSS pixels to screen coordinates."""

	screen_x: float
	screen_y: float
	outer_width: float
	outer_height: float
	inner_width: float
	inner_height: float
	device_pixel_ratio: float
	# [screenX, screenY, clientX, clientY] of the last real mouse move on the page. The shell derives the exact
	# viewport origin from it (screenX = originX + clientX * zoom) once it knows the display scale.
	last_mouse: list[float] | None = None


class FieldOption(BaseModel):
	value: str
	label: str


class FieldKind(str, Enum):
	text = "text"
	email = "email"
	tel = "tel"
	number = "number"
	date = "date"
	textarea = "textarea"
	select = "select"
	radio = "radio"
	checkbox = "checkbox"
	file = "file"
	other = "other"


class ObservedField(BaseModel):
	field_id: str
	label: str
	name: str = ""
	kind: FieldKind
	required: bool = False
	options: list[FieldOption] = []
	value: str = ""
	checked: bool | None = None
	placeholder: str = ""
	hint: str = ""
	validation_message: str = ""
	bounds: Rect | None = None
	visible: bool = True
	disabled: bool = False


class ObservedButton(BaseModel):
	button_id: str
	text: str
	kind: Literal["next", "back", "submit", "other"]
	bounds: Rect | None = None
	disabled: bool = False


class PageObservation(BaseModel):
	target_id: str
	url: str
	title: str
	page_revision: int
	observed_at: int = Field(default_factory=now_ms)
	heading: str = ""
	step_label: str = ""
	fields: list[ObservedField] = []
	buttons: list[ObservedButton] = []
	errors: list[str] = []
	review_text: str = ""  # visible summary/total text on a review page; part of what an approval covers
	receipt_text: str = ""
	receipt_reference: str = ""
	metrics: PageMetrics | None = None
	user_edits: list[dict[str, Any]] = []


class FieldStatus(str, Enum):
	pending = "pending"
	filled = "filled"
	verified = "verified"
	missing = "missing"
	ambiguous = "ambiguous"
	user_kept = "user_kept"
	skipped = "skipped"
	error = "error"


class TaskField(BaseModel):
	"""Yuna's working state for one form field: what it should hold, where that came from, and what was observed."""

	field_id: str
	label: str
	kind: FieldKind
	required: bool
	options: list[FieldOption] = []
	profile_key: str | None = None
	source: str | None = None  # "profile:<key>", "user:answer@rev3", "user:correction@rev4"
	proposed_value: str | None = None
	observed_value: str = ""
	status: FieldStatus = FieldStatus.pending
	attempts: int = 0
	step: str = ""
	material: bool = False  # included in the spoken review before submission


class ApprovalRequest(BaseModel):
	approval_id: str = Field(default_factory=lambda: new_id("apr"))
	task_id: str
	task_revision: int
	action_kind: str
	target_origin: str
	target_element: str
	params_hash: str
	summary: list[tuple[str, str]]
	expires_at: int
	state: Literal["pending", "granted", "denied", "expired", "superseded"] = "pending"


class Question(BaseModel):
	question_id: str = Field(default_factory=lambda: new_id("q"))
	field_id: str
	prompt: str
	choices: list[str] = []
	task_revision: int


class Task(BaseModel):
	task_id: str = Field(default_factory=lambda: new_id("task"))
	kind: Literal["form_fill", "guide", "answer", "research", "workflow", "browse", "publish", "sign_in"]
	goal: str
	target_id: str | None = None
	target_url: str = ""
	revision: int = 1
	execution_generation: int = 1
	status: TaskStatus = TaskStatus.running
	status_detail: str = ""
	fields: dict[str, TaskField] = {}
	decisions: dict[str, str] = {}  # field label (lowercased) -> value the user chose; survives re-planning
	question: Question | None = None
	approval: ApprovalRequest | None = None
	blocker: str = ""
	steps_taken: int = 0
	created_at: int = Field(default_factory=now_ms)
	updated_at: int = Field(default_factory=now_ms)
	evidence: list[str] = []
	outcome: str = ""
	workflow_id: str | None = None


class ActionKind(str, Enum):
	fill = "fill"
	select = "select"
	check = "check"
	click = "click"
	submit = "submit"
	navigate = "navigate"
	scroll = "scroll"
	key = "key"  # one key press sent to the page
	upload = "upload"  # attach a local file to a file input


class Action(BaseModel):
	action_id: str = Field(default_factory=lambda: new_id("act"))
	task_id: str
	task_revision: int
	execution_generation: int
	kind: ActionKind
	target_id: str
	element_id: str
	value: str | None = None
	# "type" sends real keystrokes; "set" assigns the value (date/time inputs ignore typed text); "rich" types into any
	# focusable editor, including contenteditable post composers.
	input_method: Literal["type", "set", "rich"] = "type"
	discloses_profile_data: bool = False
	consequential: bool = False
	approval_id: str | None = None


class ActionResult(BaseModel):
	action_id: str
	ok: bool
	outcome: Literal["done", "refused", "failed", "unknown"]
	detail: str = ""
	observed_value: str | None = None


class EventType(str, Enum):
	hello = "hello"
	task_updated = "task_updated"
	say = "say"
	caption = "caption"
	highlight = "highlight"
	clear_highlight = "clear_highlight"
	busy = "busy"
	notice = "notice"
	error = "error"
	live_audio = "live_audio"
	live_state = "live_state"
	transcript = "transcript"
	desktop_request = "desktop_request"  # agent -> shell: run one typed Windows operation (never replayed)
	ui = "ui"  # agent -> shell: show/hide the capsule ("Hide Yuna")
	cloud_consent = "cloud_consent"  # agent -> shell: may this screenshot / page text go to Gemini? (and its outcome)
	ai_status = "ai_status"  # agent -> shell: provider mode and per-job readiness changed
	confirm = "confirm"  # agent -> shell: yes/no for a non-form action (recycle a file, add to cart…) and its outcome
	reading = "reading"  # agent -> shell: read a chapter aloud / pause / resume / seek / stop
	reminder = "reminder"  # agent -> shell: a reminder is due (Windows notification + spoken), or the list changed
	today = "today"  # agent -> shell: timers, focus, tasks and habits, whenever one changes (the widget and home window)


class Event(BaseModel):
	event_id: str = Field(default_factory=lambda: new_id("evt"))
	sequence: int = 0
	timestamp: int = Field(default_factory=now_ms)
	session_id: str = ""
	task_id: str | None = None
	task_revision: int | None = None
	execution_generation: int | None = None
	action_id: str | None = None
	event_type: EventType
	payload: dict[str, Any] = {}
	source: Literal["controller", "executor", "gemini", "stt", "system", "assistant"] = "controller"


# ---- messages from the desktop shell ----


class ClientCommand(BaseModel):
	"""A finalized user intent from the shell. Partial transcripts are never sent as commands."""

	type: Literal[
		"utterance",  # finalized speech or typed text
		"control",  # stop / pause / continue / dismiss: handled without any model call
		"approval",  # explicit approve/deny button
		"answer",  # explicit choice clicked in a question card
		"activate",  # user opened Yuna: capture the browser target before anything else
		"live_start",
		"live_stop",
		"live_audio",
		"subscribe",
		"desktop_result",  # shell -> agent: outcome of a desktop_request
		"desktop_hello",  # shell -> agent: the Windows layer is available, and which commands this shell knows
		"desktop_windows",  # shell -> agent: the open windows changed (never logged)
		"cloud_consent",  # shell -> agent: the owner answered a cloud-transfer question
		"confirm",  # shell -> agent: the owner answered a confirmation card
		"reading_progress",  # shell -> agent: a paragraph was read to the end, or reading was interrupted
	]
	command_id: str = Field(default_factory=lambda: new_id("cmd"))
	text: str = ""
	# hold/release bracket the user speaking: no new mutation starts while they might be changing the task.
	control: Literal["stop", "pause", "continue", "dismiss", "hold", "release"] | None = None
	approval_id: str | None = None
	approve: bool | None = None
	question_id: str | None = None
	choice: str | None = None
	input_mode: Literal["voice", "keyboard"] = "voice"
	audio_b64: str | None = None
	consent_id: str | None = None
	confirm_id: str | None = None
	doc_id: str | None = None  # reading_progress
	index: int | None = None  # reading_progress: paragraph index within the chapter
	state: str | None = None  # reading_progress: spoken | interrupted
	last_sequence: int | None = None
	voice: str | None = None  # live_start: Yuna's voice for this session
	greet: bool | None = None  # live_start: greet the user (wake phrase without a command)
	request_id: str | None = None
	ok: bool | None = None
	result: dict[str, Any] | None = None
	error: str | None = None
