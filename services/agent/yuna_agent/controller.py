"""The single authoritative task controller.

Conversation (voice in, speech out) and execution (browser actions) are separate: the controller turns finalized
intents into task changes, and a task's flow runs as its own asyncio task so audio and interruptions never wait on it.

Integrity rules enforced here and in PermissionGate:
- every change to the task's goal or constraints increments `revision` and `execution_generation`;
- a flow only acts while its generation is current, and the gate refuses anything planned for an older one;
- "stop" bumps the generation immediately, without any model call, and reports an action already in flight;
- approvals are bound to revision, origin, button and a hash of the material values, and expire.

Page actions asked for directly ("click Sign in", "open the third one") go through the same gate. They run under a
short-lived `page_task`, so they don't disturb a half-filled form; "stop" and the next page action invalidate it.
Anything that posts, sends, buys or deletes becomes a full task with its own approval (approve_and_click).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import re
import time
from urllib.parse import urlsplit
from collections import OrderedDict
from collections.abc import Awaitable, Callable

from . import intents, workflows
from .assistant import carries_own_words, route_locally
from .browser.cdp import CDPDisconnected, CDPError
from .browser.session import BrowserSession, BrowserUnavailable
from .config import Settings
from .contracts import (
	TERMINAL_STATUSES,
	Action,
	ActionKind,
	ActionResult,
	ApprovalRequest,
	ClientCommand,
	EventType,
	FieldKind,
	FieldStatus,
	ObservedButton,
	ObservedField,
	PageObservation,
	Question,
	Task,
	TaskField,
	TaskStatus,
	now_ms,
)
from .events import EventBus
from .matcher import CONSENT, best_option, express_value, normalize, option_for_label, place_field, tidy_answer
from .screen_find import ocr_match
from .permissions import PermissionGate, origin_of, params_hash
from .sites import site_host
from .surfaces import is_window
from .store import Store
from .timers import TOOLS as TIMER_TOOLS

log = logging.getLogger("yuna.controller")
# "Leave that blank" while a form question is open, and the answer that stands for it.
SKIP = re.compile(r"^(?:skip|skip (?:it|that|this|this one|that one)|leave (?:it|that|this)(?: one)? (?:blank|empty|out)|leave (?:it|that)|blank|nothing|none of (?:them|these)|not applicable|n/?a|next(?: one)?|i don'?t (?:know|have (?:one|it))|छोड|छोडिदेऊ|khali)$", re.I)
BLANK = "\0blank"
DONE_TEXT = re.compile(r"\b(thank you|thanks for|success(?:ful(?:ly)?)?|received|submitted|saved|completed?|confirmed|all set|we'?ll be in touch)\b", re.I)
MATERIAL_LABEL = re.compile(r"\b(name|email|program|major|intake|term|course|amount|total|price|quantity|date of birth)\b", re.I)


class Superseded(Exception):
	"""The flow's generation is no longer current: stop quietly, the controller has already said what happened."""


class Controller:
	def __init__(self, bus: EventBus, browser: BrowserSession, gate: PermissionGate, store: Store, settings: Settings, brain=None) -> None:
		self.bus = bus
		self.browser = browser
		self.gate = gate
		self.store = store
		self.settings = settings
		self.brain = brain  # local model by default; Gemini only for jobs the owner switched on (brain.py)
		self.consents = None  # CloudConsent: pending "send this to Gemini?" questions
		self.confirmations = None  # yes/no for non-form actions (confirm.py)
		self.assistant = None  # set by app.py: the desktop assistant shares this controller's stop
		self.task: Task | None = None
		self.page_task: Task | None = None  # the current one-off page action (click, type, open an item)
		self.last_completed: Task | None = None
		self._flow: asyncio.Task | None = None
		self._waiter: asyncio.Future | None = None  # answer or approval the flow is waiting for
		self._waiting_for: str = ""
		self._running = asyncio.Event()
		self._running.set()
		self._hold_until = 0.0
		self._in_flight: Action | None = None
		self._selected_target: dict | None = None
		self._seen_commands: OrderedDict[str, None] = OrderedDict()
		self._last_spoken = ""
		self._last_private = False
		self._acks: list[str] = []
		self._written: dict[str, str] = {}  # element id -> value Yuna last wrote (to recognise user edits)
		self._workflow_hints: dict[str, str] = {}
		self._back_moves = 0
		self._stuck = 0  # times in a row that Next led to the same questions
		self._final_answer_heard = ""  # last finalized user words, used to ground model-relayed approvals
		self._submitted_tasks: set[str] = set()  # tasks whose submit click was sent (receipt = completion)

	# ------------------------------------------------------------------ events and speech

	def _emit(self, event_type: EventType, payload: dict | None = None, **fields) -> None:
		task = self.task
		if task is not None:
			fields.setdefault("task_id", task.task_id)
			fields.setdefault("task_revision", task.revision)
			fields.setdefault("execution_generation", task.execution_generation)
		self.bus.emit(event_type, payload or {}, **fields)

	def say(self, text: str, kind: str = "info", private: bool = False) -> None:
		"""Speak and caption. The shell drops a `say` whose generation is older than the task's current one. `private`
		words quote a page: they are spoken on this PC and never handed to a cloud voice."""
		self._last_spoken, self._last_private = text, private
		self._emit(EventType.say, {"text": text, "kind": kind, **({"private": True} if private else {})})

	def publish(self) -> None:
		if self.task is None:
			self._emit(EventType.task_updated, {"task": None})
			return
		self.task.updated_at = now_ms()
		self._emit(EventType.task_updated, {"task": self.task.model_dump(mode="json")})

	@contextlib.asynccontextmanager
	async def busy(self, label: str):
		"""Brackets real pending work. The shell shows its loading loop only if this outlasts a short threshold."""
		token = f"busy_{time.monotonic_ns()}"
		self._emit(EventType.busy, {"id": token, "label": label, "active": True})
		try:
			yield
		finally:
			self._emit(EventType.busy, {"id": token, "label": label, "active": False})

	# ------------------------------------------------------------------ commands

	async def handle_command(self, command: ClientCommand) -> None:
		if command.command_id in self._seen_commands:
			return  # a re-sent command (UI reconnect, double click) never repeats its effect
		self._seen_commands[command.command_id] = None
		while len(self._seen_commands) > 500:
			self._seen_commands.popitem(last=False)

		if command.type == "activate":
			if self.assistant is not None:
				self.assistant.capture_foreground_soon()  # the window the user was in, for typing/dictation
			await self._capture_target()
		elif command.type == "control" and command.control:
			await self.control(command.control)
		elif command.type == "utterance":
			await self.utterance(command.text, command.input_mode)
		elif command.type == "answer":
			task = self.task
			if task and task.question and command.question_id == task.question.question_id and command.choice:
				self._resolve_waiter("answer", command.choice)
		elif command.type == "confirm" and command.confirm_id and self.confirmations is not None:
			self.confirmations.resolve(command.confirm_id, bool(command.approve))
		elif command.type == "approval":
			task = self.task
			if task and task.approval and command.approval_id == task.approval.approval_id and task.approval.state == "pending":
				self._grant_or_deny(bool(command.approve), source=f"approval card ({command.input_mode})")

	async def _capture_target(self) -> None:
		"""Called the moment Yuna is opened, before its own UI could take focus."""
		try:
			target = await asyncio.wait_for(self.browser.focused_target(), 2.0)
		except (BrowserUnavailable, CDPError, asyncio.TimeoutError, OSError):
			target = None
		if target and not self.gate.domain_blocked(target.get("url", "")):
			self._selected_target = target
		elif target:
			self._selected_target = target  # still useful for "where is", but forms there will be refused by the gate
		self._emit(EventType.notice, {"kind": "target", "url": (target or {}).get("url", ""), "title": (target or {}).get("title", "")})

	async def control(self, control: str) -> None:
		if control == "hold":
			self._hold_until = time.monotonic() + 4.0
			return
		if control == "release":
			self._hold_until = 0.0
			return
		if control == "stop":
			await self.stop()
		elif control == "pause":
			self.pause()
		elif control == "continue":
			await self.resume()
		elif control == "dismiss":
			# Hiding the card is not cancelling: the task keeps its state.
			self._emit(EventType.clear_highlight, {})

	async def utterance(self, text: str, input_mode: str = "voice") -> None:
		self._hold_until = 0.0
		journal = getattr(self.assistant, "journal", None)
		if journal is not None:
			journal.begin(text)  # a new request: what succeeds from here can be remembered
		if self.consents is not None and self.consents.pending:
			# A spoken yes/no answers the pending "send this to Gemini?" question first; anything else means no.
			answer = intents.classify(text, question_pending=False, approval_pending=True).kind
			self.consents.resolve_latest(answer == "approve")
			if answer in ("approve", "deny"):
				return
		if self.confirmations is not None and self.confirmations.pending:
			# The same rule for "move this to the Recycle Bin?" / "add to cart?": yes or no; anything else is a no.
			answer = intents.classify(text, question_pending=False, approval_pending=True).kind
			self.confirmations.resolve_latest(answer == "approve")
			if answer in ("approve", "deny"):
				return
		windows = getattr(self.assistant, "windows", None)
		if windows is not None and windows.question is not None and await windows.answer(text):
			return  # an app asked "save changes?" while closing, and this was the answer
		self._final_answer_heard = text
		# "Post this: Do not miss it. See you!" is one request: not split at sentences, not mistaken for filling a form.
		if self.assistant is not None and not self._awaiting_reply() and carries_own_words(text):
			if await self.assistant.handle(text.strip()):
				return
		for segment in intents.segments(text):
			timers = getattr(self.assistant, "timers", None)
			if timers is not None and await timers.answer(intents.clean(intents.strip_wake(segment))):
				continue  # a timer is going off, and this was "stop" or "snooze"
			if timers is not None and (routed := route_locally(segment)) is not None and routed[0] in TIMER_TOOLS:
				await self.assistant.run_tool(*routed)  # also in the middle of a form: it isn't an answer to it
				continue
			reading = getattr(getattr(self.assistant, "browse", None), "reader", None)
			action = intents.reading_control(segment) if reading is not None and reading.active is not None else None
			if action is not None:
				await self.assistant.run_tool("reading_control", {"action": action})
				continue
			feed = getattr(self.assistant, "feed", None)
			steer = intents.feed_control(segment) if feed is not None and feed.running else None
			if steer is not None:
				await self.assistant.run_tool("feed_control", {"action": steer})
				continue
			task = self.task
			waiting = self._awaiting_reply()
			intent = intents.classify(
				segment,
				question_pending=bool(task and task.question and task.status == TaskStatus.needs_input),
				approval_pending=bool(task and task.approval and task.approval.state == "pending"),
			)
			form_active = bool(task and task.kind == "form_fill" and task.status not in TERMINAL_STATUSES)
			# Everything that isn't about a form goes to the assistant (apps, music, volume, files, dictation…). A form
			# waiting on the user keeps priority, so "yes"/"Computer Science" can't be mistaken for a desktop command.
			# "Pause" / "pause the music" / "stop the song" with no form in progress is about media, not a task.
			media_control = intent.kind in ("pause", "continue", "stop") and not form_active and route_locally(segment) is not None
			if self.assistant is not None and not waiting and (intent.kind in ("open", "dismiss") or media_control or (intent.kind == "correction" and not form_active)):
				if await self.assistant.handle(segment):
					continue
			await self._dispatch(intent)

	def _awaiting_reply(self) -> bool:
		"""A question or a form is waiting on the user, so what they say next is about it first."""
		task = self.task
		return bool(task and (
			(task.status == TaskStatus.needs_input and task.question)
			or (task.kind == "form_fill" and task.status in (TaskStatus.needs_input, TaskStatus.needs_approval))
		))

	async def _dispatch(self, intent: intents.Intent) -> None:
		kind = intent.kind
		task = self.task
		if kind == "empty":
			return
		if kind == "stop":
			shopping = getattr(self.assistant, "shopping", None)
			ends_shopping = shopping is not None and shopping.active and re.search(r"\b(shop|shopping|buy|buying|cart|daraz)\b", intent.text)
			await self.stop()
			if ends_shopping:
				await self.assistant.run_tool("stop_shopping", {})  # "never mind, I don't want to shop now": close its tab too
		elif kind in VOICE_UI:
			self._emit(EventType.ui, VOICE_UI[kind])
			if kind == "speech_mute":
				self.say("Muted. I'll stay quiet until you say unmute.", "info")
			elif kind == "speech_unmute":
				self.say("I can talk again.", "info")
		elif kind == "pause":
			self.pause()
		elif kind == "continue":
			await self.resume()
		elif kind == "approve":
			self._grant_or_deny(True)
		elif kind == "deny":
			self._grant_or_deny(False)
		elif kind == "status":
			self.say(self.describe_status())
		elif kind == "repeat":
			self.say(self._last_spoken or "I haven't said anything yet.", private=self._last_private)
		elif kind == "read_back":
			self.say(self.read_back())
		elif kind == "remember":
			self.remember_workflow()
		elif kind == "run_workflow":
			await self.run_workflow(intent.slots.get("name", ""), intent.slots.get("value", ""))
		elif kind == "answer":
			self._resolve_waiter("answer", intent.slots.get("answer", intent.text))
		elif kind == "correction":
			await self.correct(intent)
		elif kind == "fill":
			await self.start_form_task(intent.text)
		elif kind == "where":
			await self.where_is(intent.slots.get("query", ""))
		elif kind == "dismiss":
			self._emit(EventType.clear_highlight, {})
		else:
			await self.open_request(intent.text, task)

	# ------------------------------------------------------------------ task lifecycle

	def _supersede(self, reason: str) -> None:
		"""Change of plan: invalidate queued work, pending questions and approvals of the old generation."""
		task = self.task
		if task is None:
			return
		task.revision += 1
		task.execution_generation += 1
		if task.approval and task.approval.state in ("pending", "granted"):
			task.approval.state = "superseded"
		task.approval = None
		task.question = None
		self._cancel_waiter(reason)

	def _cancel_waiter(self, reason: str) -> None:
		if self._waiter and not self._waiter.done():
			self._waiter.set_exception(Superseded(reason))
		self._waiter = None
		self._waiting_for = ""

	def _resolve_waiter(self, kind: str, value) -> None:
		if self._waiter and not self._waiter.done() and self._waiting_for == kind:
			self._waiter.set_result(value)
		elif kind == "answer":
			self.say("I wasn't waiting for an answer just now.")

	def _vision_ready(self) -> bool:
		ready = getattr(self.brain, "ready", None)
		return bool(ready and ready("vision")[0])

	def _alive(self, generation: int) -> bool:
		task = self.task
		return task is not None and task.execution_generation == generation and task.status not in TERMINAL_STATUSES

	def _check(self, generation: int) -> None:
		if not self._alive(generation):
			raise Superseded("generation changed")

	async def stop(self) -> None:
		task = self.task
		caller = " < ".join(frame.function for frame in inspect.stack()[1:4])
		log.info("stop requested (task %s, status %s) via %s", task.task_id if task else None, task.status if task else None, caller)
		self._emit(EventType.clear_highlight, {})
		self._emit(EventType.ui, {"action": "stop_speech"})  # what Yuna is saying stops now; her voice isn't muted
		if self.consents is not None:
			self.consents.deny_all()  # nothing goes to the cloud after a stop
		if self.confirmations is not None:
			self.confirmations.deny_all()  # and no pending file/cart/clipboard action goes ahead
		if self.assistant is not None:
			self.assistant.cancel_all()  # desktop actions in flight (opening an app, finding a song) end here too
		self.end_page_task()  # anything planned for a page action is stale from this instant
		if task is None or task.status in TERMINAL_STATUSES:
			self.say("Stopped.", "result")
			return
		task.execution_generation += 1  # from this instant the gate refuses everything already planned
		task.status = TaskStatus.cancelled
		self._cancel_waiter("stopped")
		self._running.set()
		in_flight = self._in_flight
		if in_flight is not None and in_flight.kind in (ActionKind.submit, ActionKind.click):
			task.status = TaskStatus.outcome_unknown
			task.status_detail = "Stopped while a click was being sent; I can't undo it."
			self.say("I stopped. The last click was already sent, so its result is unconfirmed.", "result")
		elif task.kind == "form_fill":
			task.status_detail = "Stopped by you. Everything already filled stays on the page."
			self.say("Stopped. What's already filled stays on the page.", "result")
		else:
			task.status_detail = "Stopped by you. Nothing else will be done."
			self.say("Stopped. Nothing else will be done.", "result")
		self.store.record_activity(task.task_id, task.kind, task.status.value, task.goal, task.evidence)
		self.publish()

	def pause(self) -> None:
		task = self.task
		if task is None or task.status in TERMINAL_STATUSES:
			self.say("Nothing is running.")
			return
		self._running.clear()
		task.status = TaskStatus.paused
		task.status_detail = "Paused. Say continue when you're ready."
		self.say("Paused.")
		self.publish()

	async def resume(self) -> None:
		task = self.task
		if task is None:
			self.say("There's nothing to continue.")
			return
		if task.kind != "form_fill" and task.status not in TERMINAL_STATUSES:
			# Only a form can be picked up from the page. Anything else is asked for again, so nothing is ever re-sent.
			self.say("I'm waiting for you." if task.status == TaskStatus.needs_input else "Ask me again and I'll pick it up from what's on the page.")
			return
		if task.kind == "form_fill" and task.status in (TaskStatus.paused, TaskStatus.outcome_unknown, TaskStatus.blocked):
			self._supersede("resumed")
			task.status = TaskStatus.running
			task.status_detail = "Checking the page again."
			self._running.set()
			self.publish()
			self.say("Continuing from what's on the page now.")
			self._start_flow()
		elif task.status in TERMINAL_STATUSES:
			self.say("That task already finished.")
		else:
			self.say("I'm already working on it.")

	async def start_form_task(self, goal: str, workflow: dict | None = None) -> None:
		if self.task and self.task.status not in TERMINAL_STATUSES:
			# A new request replaces the old one; nothing from the old generation can run after this.
			self.task.execution_generation += 1
			self.task.status = TaskStatus.cancelled
			self._cancel_waiter("replaced")
		target, here = self._selected_target, getattr(self.browser, "window_target", None)
		window = None
		if here is not None:
			with contextlib.suppress(CDPError, asyncio.TimeoutError, OSError):
				window = await asyncio.wait_for(here(), 8)
		if window is not None:
			target = self._selected_target = window  # the form in the window the owner is in: any app, or their own browser
		elif target is not None:
			# The tab captured at activation may have closed since; fall back to the focused one.
			try:
				live = {t["targetId"]: t for t in await asyncio.wait_for(self.browser.page_targets(), 3)}
				target = live.get(target["targetId"])
			except (BrowserUnavailable, CDPError, asyncio.TimeoutError, OSError):
				target = None
		if target is None:
			try:
				target = await asyncio.wait_for(self.browser.focused_target(), 3)
			except (BrowserUnavailable, CDPError, asyncio.TimeoutError, OSError) as error:
				message = str(error) if isinstance(error, BrowserUnavailable) else "I couldn't reach the Yuna browser."
				self.say(message, "error")
				self._emit(EventType.error, {"kind": "browser", "message": message})
				return
		if target is None:
			self.say("I don't see a page open in the Yuna browser.", "error")
			return
		blocked = self.gate.domain_blocked(target.get("url", ""))
		if blocked and await self.allow_site(target.get("url", ""), "fill"):
			blocked = None
		if blocked:
			self.say("I'm not allowed to fill forms on this site. You can allow it in settings.", "error")
			self._emit(EventType.error, {"kind": "permission", "message": blocked})
			return
		self.task = Task(kind="form_fill", goal=goal, target_id=target["targetId"], target_url=target.get("url", ""))
		self.task.status_detail = "Reading the form."
		self._written.clear()
		self._acks.clear()
		self._back_moves = 0
		self._stuck = 0
		self._workflow_hints = {}
		if workflow:
			self.task.workflow_id = workflow["workflow_id"]
			for step in workflow["body"].get("steps", []):
				for field in step.get("fields", []):
					if field.get("profile_key"):
						self._workflow_hints[normalize(field["label"])] = field["profile_key"]
		self.publish()
		self.say("On it.")
		self._start_flow()

	def _start_flow(self) -> None:
		task = self.task
		assert task is not None
		generation = task.execution_generation
		self._flow = asyncio.create_task(self._run_flow(generation))  # referenced by self._flow until replaced

	async def _run_flow(self, generation: int) -> None:
		task = self.task
		try:
			await self._form_flow(generation)
		except Superseded:
			return
		except BrowserUnavailable as error:
			if self._alive(generation) and task:
				task.status = TaskStatus.blocked
				task.blocker = str(error)
				self.say("I lost the browser. Your form is still open; say continue once it's back.", "error")
				self.publish()
		except (CDPDisconnected, ConnectionError, OSError):
			if self._alive(generation) and task:
				task.status = TaskStatus.blocked
				task.blocker = "browser connection dropped"
				self.say("I lost the connection to the browser. Your form is still open.", "error")
				self.publish()
		except Exception:
			log.exception("flow failed")
			if self._alive(generation) and task:
				task.status = TaskStatus.failed
				task.status_detail = "Something went wrong on my side."
				self.say("Something went wrong on my side. Your form is still open.", "error")
				self.publish()

	# ------------------------------------------------------------------ the form flow

	async def _observe(self, generation: int) -> PageObservation:
		task = self.task
		assert task is not None and task.target_id
		self._check(generation)
		observation = await self.browser.observe(task.target_id)
		self._check(generation)
		return observation

	def _task_field(self, field: ObservedField, observation: PageObservation) -> TaskField:
		task = self.task
		assert task is not None
		existing = task.fields.get(field.field_id)
		if existing is None:
			existing = TaskField(
				field_id=field.field_id,
				label=field.label,
				kind=field.kind,
				required=field.required,
				options=field.options,
				step=observation.step_label or observation.heading,
			)
			task.fields[field.field_id] = existing
		existing.observed_value = field.value if field.kind != FieldKind.checkbox else ("checked" if field.checked else "")
		existing.options = field.options
		existing.material = bool(MATERIAL_LABEL.search(field.label)) or bool(existing.source and existing.source.startswith("user"))
		return existing

	def _decision_for(self, field: ObservedField) -> str | None:
		task = self.task
		assert task is not None
		return task.decisions.get(normalize(field.label))

	def _plan(self, field: ObservedField, task_field: TaskField, profile: dict[str, str]) -> tuple[str, str | None, str]:
		"""('fill', entry, source) | ('ask', None, reason) | ('consent', None, '') | ('skip', None, reason)"""
		decision = self._decision_for(field)
		if decision == BLANK:
			return "skip", None, "left blank, as you asked"
		if decision is not None:
			entry, problem = express_value(field, decision)
			if entry is None:
				return "ask", None, problem
			return "fill", entry, task_field.source or "user"
		placement = place_field(field, self._workflow_hints)
		if placement.consent:
			return "consent", None, ""
		if placement.profile_key and placement.profile_key in profile:
			entry, problem = express_value(field, profile[placement.profile_key])
			task_field.profile_key = placement.profile_key
			if entry is None:
				return "ask", None, problem
			task_field.source = f"profile:{placement.profile_key}"
			return "fill", entry, task_field.source
		if field.required:
			return "ask", None, placement.reason or "not in your approved profile"
		return "skip", None, "optional and not in your profile"

	@staticmethod
	def _same_value(field: ObservedField, entry: str) -> bool:
		if field.kind in (FieldKind.select, FieldKind.radio):
			return normalize(field.value) == normalize(entry)
		return _same_text(field.kind, field.value, entry)

	async def _form_flow(self, generation: int) -> None:
		task = self.task
		assert task is not None
		profile = await asyncio.to_thread(self.store.approved_values, is_demo_page(task.target_url))
		idle_rounds = 0
		while True:
			self._check(generation)
			await self._running.wait()
			task.steps_taken += 1
			if task.steps_taken > self.settings.max_task_steps:
				task.status = TaskStatus.blocked
				task.blocker = "step limit reached"
				task.status_detail = "Stopped after too many steps, to be safe."
				self.say("I've taken more steps than I expected, so I stopped to be safe. Your form is still open.", "error")
				self.publish()
				return
			async with self.busy("Reading the page"):
				observation = await self._observe(generation)
			if observation.receipt_reference and task.task_id in self._submitted_tasks:
				await self._finish_with_receipt(observation)
				return
			self._absorb_user_edits(observation)

			missing: list[tuple[ObservedField, TaskField, str]] = []
			consents: list[ObservedField] = []
			acted = False
			for field in observation.fields:
				if not field.visible or field.disabled or field.kind == FieldKind.file:
					continue
				task_field = self._task_field(field, observation)
				plan, entry, detail = self._plan(field, task_field, profile)
				if plan == "consent":
					consents.append(field)
					task_field.status = FieldStatus.pending
					continue
				if plan == "skip":
					if task_field.status in (FieldStatus.pending, FieldStatus.missing):
						task_field.status = FieldStatus.skipped
					continue
				if plan == "ask":
					if field.value and task_field.status in (FieldStatus.user_kept, FieldStatus.verified):
						continue
					if field.required:
						task_field.status = FieldStatus.missing if "match" not in detail else FieldStatus.ambiguous
						missing.append((field, task_field, detail))
					continue
				assert entry is not None
				if self._same_value(field, entry):
					task_field.status = FieldStatus.verified
					task_field.observed_value = field.value
					self._ack_if_corrected(task_field)
					continue
				if task_field.status == FieldStatus.user_kept:
					continue
				if task_field.attempts >= 2:
					# Bounded recovery: a field that won't take the value becomes a question, not a loop.
					if task_field.status != FieldStatus.ambiguous:
						task_field.status = FieldStatus.error
						missing.append((field, task_field, "couldn't enter"))
					continue
				task_field.attempts += 1
				await self._fill(generation, observation, field, task_field, entry)
				acted = True
			self.publish()
			if acted:
				idle_rounds = 0
				continue  # re-observe after changes: pages often reveal fields or validation after input

			invalid = [field for field in observation.fields if field.validation_message and field.value]
			if invalid:
				field = invalid[0]
				task_field = task.fields[field.field_id]
				await self._ask(generation, field, f"The page says “{field.validation_message}”. What should I put for {field.label}?")
				continue

			if missing:
				field, task_field, detail = missing[0]
				await self._ask(generation, field, self._question_text(field, detail))
				continue

			if await self._go_back_for_off_page_decisions(generation, observation):
				continue

			next_button = next((b for b in observation.buttons if b.kind == "next" and not b.disabled), None)
			submit_button = next((b for b in observation.buttons if b.kind == "submit" and not b.disabled), None)
			if next_button and not consents:
				await self._advance(generation, observation, next_button)
				continue
			if submit_button:
				await self._submit(generation, observation, submit_button, consents)
				return
			idle_rounds += 1
			if idle_rounds > 2:
				task.status = TaskStatus.blocked
				task.blocker = "no way forward found"
				task.status_detail = "I filled what I could but don't see how to continue on this page."
				self.say("I filled what I could, but I don't see how to continue on this page. Over to you.", "result")
				self.publish()
				return

	def _absorb_user_edits(self, observation: PageObservation) -> None:
		"""Values the user typed themselves win: Yuna won't overwrite them and says so."""
		task = self.task
		assert task is not None
		edited = {edit.get("element_id") for edit in observation.user_edits}
		for field in observation.fields:
			if field.field_id in edited:
				task_field = task.fields.get(field.field_id)
				if task_field and task_field.status != FieldStatus.user_kept:
					task_field.status = FieldStatus.user_kept
					task_field.source = "user:typed"
					task_field.observed_value = field.value
					self._emit(EventType.notice, {"kind": "user_edit", "label": field.label})

	def _question_text(self, field: ObservedField, detail: str) -> str:
		label = field.label.rstrip(":")
		if field.options and len(field.options) <= 6:
			choices = ", ".join(option.label for option in field.options[:-1]) + f", or {field.options[-1].label}"
			return f"What should I choose for {label}? {choices}."
		if "match" in detail:
			return f"I'm not sure which {label} you mean. Which one should I pick?"
		if "couldn't enter" in detail:
			return f"I couldn't enter {label} on this page. What should it be? Or fill it yourself and say continue."
		if "format" in detail:
			return f"Which format does {label} need? I didn't want to guess."
		return f"I need your {label.lower()}."

	async def _ask(self, generation: int, field: ObservedField, prompt: str) -> str:
		task = self.task
		assert task is not None
		task.question = Question(
			field_id=field.field_id,
			prompt=prompt,
			choices=[option.label for option in field.options][:12],
			task_revision=task.revision,
		)
		task.status = TaskStatus.needs_input
		task.status_detail = prompt
		await self._highlight(generation, field.field_id, field.label, "question")
		self.publish()
		self.say(prompt, "question")
		answer = str(await self._wait("answer", generation))
		if SKIP.match(answer.strip(" .,!?")):
			answer = BLANK
		else:
			answer = tidy_answer(field, answer)
		# The user's answer stands even if they corrected something else in the same breath.
		self._record_decision(field, answer, "answer")
		self._check(generation)
		task.question = None
		task.status = TaskStatus.running
		task.status_detail = "Left blank." if answer == BLANK else f"Got it: {answer}."
		self.publish()
		return answer

	async def _wait(self, kind: str, generation: int, timeout: float | None = None):
		self._check(generation)
		waiter = asyncio.get_running_loop().create_future()
		self._waiter = waiter
		self._waiting_for = kind
		try:
			if timeout is None:
				return await waiter
			return await asyncio.wait_for(asyncio.shield(waiter), timeout)
		finally:
			if self._waiter is waiter:  # never clear a newer flow's waiter
				self._waiting_for = ""
				self._waiter = None

	def _record_decision(self, field: ObservedField, value: str, how: str) -> None:
		task = self.task
		assert task is not None
		task.decisions[normalize(field.label)] = value
		task_field = task.fields.get(field.field_id)
		if task_field:
			task_field.source = f"user:{how}@rev{task.revision}"
			task_field.status = FieldStatus.pending
			task_field.attempts = 0

	def _ack_if_corrected(self, task_field: TaskField) -> None:
		if task_field.label in self._acks:
			self._acks.remove(task_field.label)
			self.say(f"Done. {task_field.label.rstrip(':')} is now {task_field.observed_value}.", "result")

	async def _fill(self, generation: int, observation: PageObservation, field: ObservedField, task_field: TaskField, entry: str) -> None:
		task = self.task
		assert task is not None and task.target_id
		if field.kind == FieldKind.select:
			option = option_for_label(field, entry)
			kind, value = ActionKind.select, option.value if option else entry
		elif field.kind == FieldKind.radio:
			option = option_for_label(field, entry)
			kind, value = ActionKind.check, option.value if option else ""
		elif field.kind == FieldKind.checkbox:
			kind, value = ActionKind.check, field.field_id
		else:
			kind, value = ActionKind.fill, entry
		input_method = "set" if field.kind == FieldKind.date else "type"
		action = Action(
			task_id=task.task_id,
			task_revision=task.revision,
			execution_generation=generation,
			kind=kind,
			target_id=task.target_id,
			element_id=field.field_id,
			value=value,
			input_method=input_method,
			discloses_profile_data=bool(task_field.source and task_field.source.startswith("profile")),
		)
		task.status_detail = f"Filling {field.label}."
		await self._highlight(generation, field.field_id, field.label, "focus")
		result = await self._execute(action, observation.url)
		if not result.ok:
			task_field.status = FieldStatus.error
			if "superseded" in result.detail:
				raise Superseded(result.detail)
			self._emit(EventType.notice, {"kind": "refused", "label": field.label, "detail": result.detail})
			return
		# Verify from the page itself, not from what we meant to type.
		observed = await self.browser.read_value(task.target_id, field.field_id if kind != ActionKind.check or field.kind == FieldKind.checkbox else value)
		if field.kind == FieldKind.radio:
			observed = entry if observed == "checked" else ""
		task_field.observed_value = observed
		task_field.proposed_value = entry
		matches = normalize(observed) == normalize(entry) if field.kind in (FieldKind.select, FieldKind.radio) else _same_text(field.kind, observed, entry)
		task_field.status = FieldStatus.verified if matches else FieldStatus.error
		self._written[field.field_id] = observed
		self._ack_if_corrected(task_field)

	async def _execute(self, action: Action, page_url: str, current_hash: str | None = None, task: Task | None = None) -> ActionResult:
		task = task or self.task
		assert task is not None
		async with self.browser.execution_lock:
			# Give the user the turn: while they're speaking, no new mutation starts (bounded wait).
			while time.monotonic() < self._hold_until:
				await asyncio.sleep(0.05)
			if task is self.task:
				await self._running.wait()  # "pause" holds the task it paused, not a new page request
			if action.kind in (ActionKind.click, ActionKind.submit, ActionKind.key):
				await self._wait_until_visible(action.target_id, action.execution_generation, task)
			# Checked after any wait: a stop or change while waiting makes this action stale, and the gate refuses it.
			decision = self.gate.authorize(action, task, page_url, current_hash)
			if not decision.allowed:
				return ActionResult(action_id=action.action_id, ok=False, outcome="refused", detail=decision.reason)
			self.gate.record_executed(action)
			self._in_flight = action
			try:
				if action.kind == ActionKind.fill and action.input_method == "rich":
					await self.browser.type_into(action.target_id, action.element_id, action.value or "")
				elif action.kind == ActionKind.fill and action.input_method == "set":
					await self.browser.set_value(action.target_id, action.element_id, action.value or "")
				elif action.kind == ActionKind.fill:
					await self.browser.fill_text(action.target_id, action.element_id, action.value or "")
				elif action.kind == ActionKind.select:
					await self.browser.select_option(action.target_id, action.element_id, action.value or "")
				elif action.kind == ActionKind.check:
					await self.browser.set_checked(action.target_id, action.value or action.element_id, True)
				elif action.kind in (ActionKind.click, ActionKind.submit):
					await self.browser.click(action.target_id, action.element_id)
				elif action.kind == ActionKind.key:
					await self.browser.press_key(action.target_id, action.value or "")
				elif action.kind == ActionKind.scroll:
					await self.browser.scroll_element(action.target_id, action.element_id, int(action.value or "1"))
				elif action.kind == ActionKind.upload:
					await self.browser.set_files(action.target_id, action.element_id, [action.value or ""])
				elif action.kind == ActionKind.navigate and action.element_id == "back":
					await self.browser.go_back(action.target_id)
				elif action.kind == ActionKind.navigate:
					await self.browser.navigate(action.target_id, action.value or "")
				return ActionResult(action_id=action.action_id, ok=True, outcome="done")
			except (CDPDisconnected, asyncio.TimeoutError) as error:
				return ActionResult(action_id=action.action_id, ok=False, outcome="unknown", detail=str(error))
			except CDPError as error:
				return ActionResult(action_id=action.action_id, ok=False, outcome="failed", detail=str(error))
			finally:
				self._in_flight = None

	async def _wait_until_visible(self, target_id: str, generation: int, task: Task | None = None) -> None:
		"""A click needs the tab on screen (Chrome draws nothing for a hidden page). If it's hidden, say so once and
		wait, without a timeout but stoppable, until it's back; then carry on from where we were."""
		try:
			if await self.browser.is_visible(target_id):
				return
		except (CDPError, asyncio.TimeoutError):
			return  # can't tell; the click reports its own problem
		task = task or self.task
		assert task is not None
		previous = task.status_detail
		task.status_detail = "Waiting for the browser window to be visible."
		if task is self.task:
			self.publish()
		self.say("That tab isn't showing, so I can't click in it. Bring the browser window back and I'll carry on.")
		self._emit(EventType.notice, {"kind": "browser_hidden"})
		while task.execution_generation == generation and task.status not in TERMINAL_STATUSES:
			await asyncio.sleep(0.4)
			try:
				if await self.browser.is_visible(target_id):
					break
			except (CDPError, asyncio.TimeoutError):
				continue
		if task.execution_generation == generation and task.status not in TERMINAL_STATUSES:
			task.status_detail = previous
			if task is self.task:
				self.publish()
			self.say("Thanks. Carrying on.")

	async def _highlight(self, generation: int, element_id: str, label: str, style: str) -> None:
		task = self.task
		if task is None or not task.target_id or not self._alive(generation):
			return
		try:
			rect = await self.browser.bounds(task.target_id, element_id)
			if is_window(task.target_id):
				if rect is not None:
					place = {"x": int(rect.x), "y": int(rect.y), "w": int(rect.width), "h": int(rect.height)}
					self._emit(EventType.highlight, {"screen_rect": place, "label": label, "style": style, "element_id": element_id})
				return
			metrics = await self.browser.metrics(task.target_id)
		except (CDPError, asyncio.TimeoutError):
			return
		if rect is None or metrics is None:
			return
		self._emit(
			EventType.highlight,
			{"rect": rect.model_dump(), "metrics": metrics.model_dump(), "label": label, "style": style, "element_id": element_id},
		)

	async def _advance(self, generation: int, observation: PageObservation, button: ObservedButton) -> None:
		task = self.task
		assert task is not None and task.target_id
		task.status_detail = f"Going to the next step ({button.text})."
		self.publish()
		action = Action(
			task_id=task.task_id,
			task_revision=task.revision,
			execution_generation=generation,
			kind=ActionKind.click,
			target_id=task.target_id,
			element_id=button.button_id,
		)
		result = await self._execute(action, observation.url)
		if not result.ok:
			if "superseded" in result.detail:
				raise Superseded(result.detail)
			raise CDPError(result.detail)
		async with self.busy("Waiting for the next page"):
			after = await self.browser.wait_for_change(task.target_id, observation.url, observation.heading, timeout=8)
			if after is None:
				after = await self.browser.observe(task.target_id)  # no change was seen in time: look, don't assume
		# The same questions again means the page refused to go on. Pressing Next over and over would never help.
		same = [f.label for f in after.fields] == [f.label for f in observation.fields] and after.heading == observation.heading
		self._stuck = self._stuck + 1 if same and observation.fields else 0
		if self._stuck >= 2:
			says = "; ".join([*after.errors, *(f"{f.label}: {f.validation_message}" for f in after.fields if f.validation_message)][:3])
			blank = [label for label, value in task.decisions.items() if value == BLANK]
			task.status = TaskStatus.blocked
			task.blocker = "the page won't go on"
			task.status_detail = "The page won't go to the next step."
			why = f" It says: {says}." if says else f" You left {blank[0]} blank, and it may be needed." if blank else ""
			self.say(f"The page won't go to the next step.{why} Tell me what to change, or fix it there and say continue.", "error", private=bool(says))
			self.publish()
			raise Superseded("stuck")

	async def _go_back_for_off_page_decisions(self, generation: int, observation: PageObservation) -> bool:
		"""A correction for a field on an earlier step: go back to it (bounded), rather than restarting the form."""
		task = self.task
		assert task is not None
		visible_labels = {normalize(field.label) for field in observation.fields}
		earlier = [
			task_field
			for task_field in task.fields.values()
			if normalize(task_field.label) in task.decisions
			and normalize(task_field.label) not in visible_labels
			and task.decisions[normalize(task_field.label)] != BLANK
			and normalize(task_field.observed_value) != normalize(task.decisions[normalize(task_field.label)])
			and task_field.status != FieldStatus.verified
		]
		if not earlier or self._back_moves >= 4:
			return False
		back = next((b for b in observation.buttons if b.kind == "back" and not b.disabled), None)
		if back is None:
			return False
		self._back_moves += 1
		task.status_detail = f"Going back to change {earlier[0].label}."
		self.publish()
		await self._advance(generation, observation, back)
		return True

	async def _submit(self, generation: int, observation: PageObservation, button: ObservedButton, consents: list[ObservedField]) -> None:
		task = self.task
		assert task is not None and task.target_id
		summary = self._material_summary()
		summary += [("Declaration", field.label) for field in consents]
		material = self._approval_params(observation, button, consents)
		approval = ApprovalRequest(
			task_id=task.task_id,
			task_revision=task.revision,
			action_kind="submit",
			target_origin=origin_of(observation.url),
			target_element=button.button_id,
			params_hash=params_hash(material),
			summary=summary,
			expires_at=now_ms() + self.settings.approval_ttl_seconds * 1000,
		)
		task.approval = approval
		task.status = TaskStatus.needs_approval
		task.status_detail = "Waiting for your go-ahead to submit."
		await self._highlight(generation, button.button_id, button.text, "approval")
		self.publish()
		spoken = "; ".join(f"{label.rstrip(':')}: {value}" for label, value in summary if label != "Declaration")
		declaration = " I'll also tick the declaration." if consents else ""
		self.say(f"Ready to submit. {spoken}.{declaration} Should I submit it?", "approval")
		try:
			granted = await self._wait("approval", generation, timeout=self.settings.approval_ttl_seconds)
		except asyncio.TimeoutError:
			approval.state = "expired"
			task.status = TaskStatus.paused
			self._running.clear()
			task.status_detail = "The approval timed out. Say continue to review again."
			self.say("I didn't submit; the approval timed out. Say continue to review it again.")
			self.publish()
			return
		if not granted:
			approval.state = "denied"
			task.status = TaskStatus.paused
			self._running.clear()
			task.status_detail = "Not submitted. Tell me what to change, or say continue."
			self.say("Okay, I won't submit. Tell me what to change.")
			self.publish()
			return
		task.status = TaskStatus.running
		task.status_detail = "Submitting."
		self.publish()
		self._remember_submit(observation.url)
		# Re-check the page right before acting: the approval covers these exact details only.
		current = await self._observe(generation)
		current_consents = [field for field in current.fields if CONSENT.search(field.label.lower()) and field.kind == FieldKind.checkbox]
		current_button = next((b for b in current.buttons if b.button_id == button.button_id), None)
		current_hash = params_hash(self._approval_params(current, button, current_consents))
		if current_button is None or current_hash != approval.params_hash:
			approval.state = "superseded"
			task.approval = None
			task.status = TaskStatus.paused
			self._running.clear()
			task.status_detail = "The details changed. Please review them again."
			self.say("The details changed after you approved, so I didn't submit. Say continue to review again.", "error")
			self.publish()
			return
		for field in current_consents:
			if not field.checked:
				result = await self._execute(
					Action(
						task_id=task.task_id,
						task_revision=task.revision,
						execution_generation=generation,
						kind=ActionKind.check,
						target_id=task.target_id,
						element_id=field.field_id,
						value=field.field_id,
						consequential=True,
						approval_id=approval.approval_id,
					),
					current.url,
					current_hash,
				)
				if not result.ok:
					raise Superseded(result.detail) if "superseded" in result.detail else CDPError(result.detail)
		submit_action = Action(
			task_id=task.task_id,
			task_revision=task.revision,
			execution_generation=generation,
			kind=ActionKind.submit,
			target_id=task.target_id,
			element_id=button.button_id,
			consequential=True,
			approval_id=approval.approval_id,
		)
		# Consent ticks change the page's checkbox state, not the approved material values.
		self._submitted_tasks.add(task.task_id)
		result = await self._execute(submit_action, current.url, current_hash)
		if not result.ok and result.outcome == "refused":
			task.status = TaskStatus.paused
			task.status_detail = f"I didn't submit: {result.detail}."
			self.say(f"I didn't submit: {result.detail}.", "error")
			self.publish()
			return
		async with self.busy("Waiting for confirmation"):
			after = await self.browser.wait_for_change(task.target_id, current.url, current.heading, timeout=12)
		if after and after.receipt_reference:
			await self._finish_with_receipt(after)
			return
		if after and not after.errors and self._went_through(current, after):
			self._finish_submitted(after)
			return
		if after and (after.errors or any(field.validation_message for field in after.fields)):
			task.approval = None
			task.status = TaskStatus.running
			self.say("The site didn't accept it yet. Let me look at what it needs.")
			self.publish()
			self._supersede("site rejected submission")
			task.status = TaskStatus.running
			self._start_flow()
			return
		# Never retry blindly: the submission may have gone through.
		task.status = TaskStatus.outcome_unknown
		task.status_detail = "I clicked submit but couldn't confirm it went through. I won't resend it."
		self.say("I couldn't confirm the submission. I won't send it again; say continue and I'll check the page.", "error")
		self.store.record_activity(task.task_id, task.kind, task.status.value, task.goal, task.evidence)
		self.publish()

	@staticmethod
	def _went_through(before: PageObservation, after: PageObservation) -> bool:
		"""No reference number, but the form itself is gone and the page says it worked (or the window closed on OK)."""
		if any(f.validation_message for f in after.fields) or {f.field_id for f in before.fields} & {f.field_id for f in after.fields}:
			return False
		return after.heading == "(closed)" or bool(DONE_TEXT.search(f"{after.heading} {after.review_text} {after.title}"))

	def _finish_submitted(self, observation: PageObservation) -> None:
		task = self.task
		assert task is not None
		closed = observation.heading == "(closed)"
		task.outcome = "Done. The window closed after I pressed the button." if closed else f"Submitted. The page says: {(observation.heading or observation.title)[:120]}."
		task.status, task.status_detail = TaskStatus.completed, task.outcome
		task.evidence = [f"url:{observation.url}", observation.heading[:200]]
		task.approval = None
		self._emit(EventType.clear_highlight, {})
		self.say(task.outcome, "result", private=True)
		self.store.record_activity(task.task_id, task.kind, task.status.value, task.goal, task.evidence)
		self.last_completed = task
		self._offer_to_remember()
		self.publish()

	def _approval_params(self, observation: PageObservation, button: ObservedButton, consents: list[ObservedField]) -> dict[str, str]:
		task = self.task
		assert task is not None
		values = {f"field:{tf.label}": tf.observed_value for tf in task.fields.values() if tf.kind != FieldKind.checkbox}
		values["origin"] = origin_of(observation.url)
		values["button"] = button.text
		values["review"] = observation.review_text
		values["consents"] = "|".join(sorted(field.label for field in consents))
		return values

	def _material_summary(self) -> list[tuple[str, str]]:
		task = self.task
		assert task is not None
		rows = [
			(tf.label, tf.observed_value)
			for tf in task.fields.values()
			if tf.material and tf.observed_value and tf.kind != FieldKind.checkbox
		]
		return rows[:8]

	async def _finish_with_receipt(self, observation: PageObservation) -> None:
		task = self.task
		assert task is not None
		task.status = TaskStatus.completed
		task.outcome = f"Submitted. Reference {observation.receipt_reference}."
		task.status_detail = task.outcome
		task.evidence = [f"receipt:{observation.receipt_reference}", f"url:{observation.url}", observation.receipt_text[:200]]
		task.approval = None
		self._emit(EventType.clear_highlight, {})
		self.say(f"Submitted and confirmed. Your reference is {spell_reference(observation.receipt_reference)}.", "result")
		self.store.record_activity(task.task_id, task.kind, task.status.value, task.goal, task.evidence)
		if task.workflow_id:
			self.store.mark_workflow_success(task.workflow_id)
		self.last_completed = task
		self._offer_to_remember()
		self.publish()

	def _grant_or_deny(self, approve: bool, source: str = "speech") -> None:
		task = self.task
		log.info("approval %s via %s (task %s)", "granted" if approve else "denied", source, task.task_id if task else None)
		if not task or not task.approval or task.approval.state != "pending" or self._waiting_for != "approval":
			self.say("There's nothing waiting for approval.")
			return
		if task.approval.task_revision != task.revision or task.approval.expires_at < now_ms():
			task.approval.state = "expired"
			self.say("That approval is out of date. Let me show you the details again.")
			return
		task.approval.state = "granted" if approve else "denied"
		self._resolve_waiter("approval", approve)

	# ------------------------------------------------------------------ one-off page actions (same gate, same stop)

	def new_page_task(self, target_id: str, url: str, goal: str) -> Task:
		"""A short-lived task for one spoken page action. It carries the generation the gate checks."""
		self.end_page_task()
		self.page_task = Task(kind="browse", goal=goal[:200], target_id=target_id, target_url=url)
		return self.page_task

	def end_page_task(self) -> None:
		if self.page_task is not None:
			self.page_task.execution_generation += 1
			self.page_task.status = TaskStatus.cancelled
			self.page_task = None

	def _remember_submit(self, url: str) -> None:
		"""An approved submission records that this site may be submitted to; every submission still asks."""
		if self.gate.sites is not None and self.gate.capability_missing(url, "submit"):
			self.gate.sites.grant(url, ["submit"])

	async def allow_site(self, url: str, capability: str = "click") -> bool:
		"""Ask once per website before acting on it; the answer is remembered and can be revoked."""
		if not self.gate.capability_missing(url, capability):
			return True
		sites = self.gate.sites
		if sites is None or self.confirmations is None or not url.startswith(("http://", "https://")) or sites.blocked(url):
			return False
		host = site_host(url)
		if capability == "upload":
			title, what, grants = f"May I attach files on {host}?", "Attach files you choose. I'll still ask for each file.", ["click", "fill", "upload"]
		else:
			title, what, grants = f"May I click and type on {host}?", "Click and type for you. I'll still ask before anything is sent, posted or bought.", ["click", "fill"]
		if capability != "upload" and getattr(self.confirmations, "standing", lambda kind: False)("site"):
			sites.grant_session(url, grants)
			return True
		if not await self.confirmations.ask("site_upload" if capability == "upload" else "site", title, [("Website", host), ("Lets Yuna", what)]):
			return False
		sites.grant(url, grants)
		return True

	async def act(
		self, task: Task, kind: ActionKind, element_id: str, value: str | None = None, *,
		input_method: str = "type", approval_id: str | None = None, current_hash: str | None = None,
	) -> ActionResult:
		"""Run one page action under `task`, authorised against the address the tab has right now."""
		assert task.target_id
		action = Action(
			task_id=task.task_id, task_revision=task.revision, execution_generation=task.execution_generation, kind=kind,
			target_id=task.target_id, element_id=element_id, value=value, input_method=input_method,
			consequential=approval_id is not None, approval_id=approval_id,
		)
		try:
			url = await self.browser.current_url(task.target_id)
		except (CDPError, asyncio.TimeoutError) as error:
			return ActionResult(action_id=action.action_id, ok=False, outcome="failed", detail=str(error))
		return await self._execute(action, url, current_hash, task=task)

	def _replace_task(self, task: Task) -> None:
		"""A new real task replaces the old one; nothing from the old generation can run after this."""
		if self.task and self.task.status not in TERMINAL_STATUSES:
			self.task.execution_generation += 1
			self.task.status = TaskStatus.cancelled
			self._cancel_waiter("replaced")
		self.end_page_task()
		self.task = task
		self._running.set()

	async def approve_and_click(
		self, *, goal: str, target_id: str, element_id: str, label: str, question: str,
		summary: list[tuple[str, str]], material: Callable[[], Awaitable[dict[str, str] | None]],
		verify: Callable[[], Awaitable[bool]], done: str,
	) -> str:
		"""Something that posts, sends, buys or deletes: show exactly what will happen, wait for a yes that is bound to
		this task, site, control and these values, re-read them, click once, and check the result. Never retried.
		Returns done | denied | changed | refused | unconfirmed | expired | cancelled."""
		url = await self.browser.current_url(target_id)
		if not await self.allow_site(url, "click"):
			return "refused"
		values = await material()
		if values is None:
			return "changed"
		task = Task(kind="publish", goal=goal[:200], target_id=target_id, target_url=url)
		self._replace_task(task)
		generation = task.execution_generation
		approval = ApprovalRequest(
			task_id=task.task_id, task_revision=task.revision, action_kind="submit", target_origin=origin_of(url),
			target_element=element_id, params_hash=params_hash(values), summary=summary,
			expires_at=now_ms() + self.settings.approval_ttl_seconds * 1000,
		)
		task.approval = approval
		task.status = TaskStatus.needs_approval
		task.status_detail = f"Waiting for your go-ahead: {label}."
		try:
			await self._highlight(generation, element_id, label, "approval")
			self.publish()
			self.say(question, "approval", private=True)  # it quotes what's on the page
			try:
				granted = await self._wait("approval", generation, timeout=self.settings.approval_ttl_seconds)
			except asyncio.TimeoutError:
				approval.state = "expired"
				self._finish_task(task, TaskStatus.cancelled, "The approval timed out. Nothing was sent.")
				return "expired"
			if not granted:
				approval.state = "denied"
				self._finish_task(task, TaskStatus.cancelled, "Not done. Nothing was sent.")
				return "denied"
			task.status = TaskStatus.running
			task.status_detail = f"{label}."
			self.publish()
			self._remember_submit(url)
			current = await material()
			now_url = await self.browser.current_url(target_id)
			self._check(generation)
			if current is None or origin_of(now_url) != approval.target_origin or params_hash(current) != approval.params_hash:
				approval.state = "superseded"
				task.approval = None
				self._finish_task(task, TaskStatus.cancelled, "The page changed after you approved, so I didn't do it.")
				return "changed"
			result = await self.act(
				task, ActionKind.submit, element_id, approval_id=approval.approval_id, current_hash=params_hash(current)
			)
			if not result.ok and result.outcome == "refused":
				self._finish_task(task, TaskStatus.cancelled, f"Not done: {result.detail}.")
				return "cancelled" if task.status == TaskStatus.cancelled or "superseded" in result.detail else "refused"
			async with self.busy("Checking that it worked"):
				confirmed = await verify()
			self._check(generation)
		except Superseded:
			return "cancelled"
		except asyncio.CancelledError:
			self._abandon(task)
			raise
		task.approval = None
		self._emit(EventType.clear_highlight, {})
		if confirmed:
			task.outcome = done
			self._finish_task(task, TaskStatus.completed, done)
			return "done"
		self._finish_task(task, TaskStatus.outcome_unknown, "I pressed it but couldn't confirm it worked. I won't press it again.")
		return "unconfirmed"

	def _abandon(self, task: Task) -> None:
		"""The request behind this task was replaced or cancelled: nothing it was waiting for can still happen."""
		if task.status in TERMINAL_STATUSES:
			return
		task.execution_generation += 1
		task.approval = None
		self._cancel_waiter("replaced")
		self._finish_task(task, TaskStatus.cancelled, "Cancelled. Nothing was sent.")

	def _finish_task(self, task: Task, status: TaskStatus, detail: str) -> None:
		if task.status in TERMINAL_STATUSES:
			return  # already stopped or replaced
		task.status = status
		task.status_detail = detail
		self.store.record_activity(task.task_id, task.kind, status.value, task.goal, task.evidence)
		if task is self.task:
			self.publish()

	async def wait_for_sign_in(
		self, *, goal: str, site: str, target_id: str, url: str,
		signed_in: Callable[[], Awaitable[bool]], timeout: float = 300, poll: float = 1.0,
	) -> str:
		"""Hold the task while the user signs in themselves (password, passkey, MFA, CAPTCHA). Yuna only watches for the
		sign-in wall to go away. Returns signed_in | timeout | cancelled."""
		task = Task(kind="sign_in", goal=goal[:200], target_id=target_id, target_url=url)
		self._replace_task(task)
		generation = task.execution_generation
		task.status = TaskStatus.needs_input
		task.blocker = "sign_in"
		task.status_detail = f"Waiting for you to sign in to {site}. I never see or keep your password."
		self.publish()
		deadline = time.monotonic() + timeout
		try:
			while self.task is task and self._alive(generation):
				if await signed_in():
					if not (self.task is task and self._alive(generation)):
						break
					self._finish_task(task, TaskStatus.completed, f"Signed in to {site}.")
					return "signed_in"
				if time.monotonic() > deadline:
					self._finish_task(task, TaskStatus.cancelled, "I stopped waiting for the sign-in.")
					return "timeout"
				await asyncio.sleep(poll)
		except asyncio.CancelledError:
			self._abandon(task)
			raise
		return "cancelled"

	# ------------------------------------------------------------------ corrections

	async def correct(self, intent: intents.Intent) -> None:
		task = self.task
		if task is None or task.kind != "form_fill" or task.status in (TaskStatus.completed, TaskStatus.cancelled):
			if self.brain and self.brain.available:
				await self.open_request(intent.text, task)
			else:
				self.say("There's no form in progress to change.")
			return
		resolved = self._resolve_correction(intent.slots)
		if resolved is None and self.brain and self.brain.available:
			resolved = await self.brain.resolve_correction(intent.text, list(task.fields.values()))
		if resolved is None:
			self.say("I couldn't tell which field you meant. Which one should I change?")
			return
		label, value = resolved
		task.decisions[normalize(label)] = value
		for task_field in task.fields.values():
			if normalize(task_field.label) == normalize(label):
				task_field.source = f"user:correction@rev{task.revision + 1}"
				task_field.status = FieldStatus.pending
				task_field.attempts = 0
		self._acks.append(label)
		self._supersede("corrected")
		task.status = TaskStatus.running
		task.status_detail = f"Changing {label} to {value}."
		self._running.set()
		self.publish()
		self._start_flow()

	def _resolve_correction(self, slots: dict[str, str]) -> tuple[str, str] | None:
		task = self.task
		assert task is not None
		fields = list(task.fields.values())
		if "field" in slots:
			wanted = normalize(slots["field"])
			best, best_score = None, 0.0
			for task_field in fields:
				label = normalize(task_field.label)
				score = 1.0 if label == wanted else 0.8 if wanted in label or label in wanted else 0.0
				if score > best_score:
					best, best_score = task_field, score
			if best is None:
				return None
			if best.options:
				option, _, ambiguous = best_option(slots["value"], best.options)
				if option is None or ambiguous:
					return None
				return best.label, option.label
			return best.label, slots["value"]
		phrase = slots.get("phrase", "")
		phrase_words = set(normalize(phrase).split())
		best_pair, best_score = None, 0.0
		for task_field in fields:
			if not task_field.options:
				continue
			label_bonus = 0.15 if phrase_words & set(normalize(task_field.label).split()) else 0.0
			stripped = " ".join(word for word in normalize(phrase).split() if word not in set(normalize(task_field.label).split()))
			option, score, ambiguous = best_option(stripped or phrase, task_field.options)
			if option is None or ambiguous:
				continue
			if score + label_bonus > best_score:
				best_pair, best_score = (task_field.label, option.label), score + label_bonus
		return best_pair

	# ------------------------------------------------------------------ everything else

	def describe_status(self) -> str:
		task = self.task
		if task is None:
			return "I'm not working on anything right now."
		if task.status == TaskStatus.needs_input and task.question:
			return f"I'm waiting for you: {task.question.prompt}"
		if task.status == TaskStatus.needs_approval:
			return "I'm waiting for your go-ahead. Say yes to do it, or no." if task.kind != "form_fill" else "Everything's filled. I'm waiting for your go-ahead to submit."
		return task.status_detail or f"The task is {task.status.value.replace('_', ' ')}."

	def read_back(self) -> str:
		task = self.task or self.last_completed
		if task is None or not task.fields:
			return "There's nothing filled in yet."
		rows = [f"{tf.label.rstrip(':')}: {tf.observed_value}" for tf in task.fields.values() if tf.observed_value and tf.kind != FieldKind.checkbox]
		return "Here's what's filled. " + ". ".join(rows) + "."

	def _new_answers(self) -> dict[str, tuple[str, str]]:
		"""What the owner told Yuna in this form that a later form will ask for too: {profile key: (label, value)}."""
		task = self.task if self.task and self.task.kind == "form_fill" else self.last_completed
		if task is None or is_demo_page(task.target_url):
			return {}
		known, new = self.store.approved_values(demo=False), {}
		for field in task.fields.values():
			value = task.decisions.get(normalize(field.label))
			key = place_field(ObservedField(field_id=field.field_id, label=field.label, kind=field.kind)).profile_key
			if key and value and value != BLANK and known.get(key) != value:
				new[key] = (field.label, value)
		return new

	def remember_answers(self) -> dict:
		new = self._new_answers()
		if not new:
			return {"ok": False, "say": "There's nothing new to remember from a form."}
		for key, (label, value) in new.items():
			self.store.set_profile_fact(key, label, value, source="your answer in a form")
		return {"ok": True, "private": True, "say": f"I'll use these next time: {', '.join(label for label, _ in new.values())}. You can change them in Settings, Memory."}

	def _offer_to_remember(self) -> None:
		if self._new_answers():
			self.say("Say remember my answers, and I won't ask for them next time.", "info")

	def remember_workflow(self) -> None:
		task = self.last_completed
		if task is None or task.status != TaskStatus.completed or task.kind != "form_fill":
			self._remember_tools()
			return
		body = build_workflow(task)
		profile_values = set(self.store.approved_values().values())
		if leaks_values(body, profile_values | set(task.decisions.values())):
			self.say("I couldn't save that workflow without including personal details, so I didn't.", "error")
			return
		name = body["name"]
		workflow_id = self.store.save_workflow(name, body)
		self._emit(EventType.notice, {"kind": "workflow_saved", "workflow_id": workflow_id, "name": name})
		self.say(f"Saved “{name}”. Say “run {name} workflow” next time.", "result")

	def _remember_tools(self) -> None:
		"""Save the last task made of Yuna's own tools (open, play, navigate) as a parameterized workflow."""
		journal = getattr(self.assistant, "journal", None)
		if journal is None:
			self.say("I can only remember a task after it finishes successfully.")
			return
		taken = {wf["name"] for wf in self.store.workflows()}
		protected = set(self.store.approved_values(demo=False).values())
		body = workflows.build(journal, protected, taken)
		if isinstance(body, str):
			self.say(body)
			return
		workflow_id = self.store.save_workflow(body["name"], body)
		self._emit(EventType.notice, {"kind": "workflow_saved", "workflow_id": workflow_id, "name": body["name"]})
		asks = [p["label"] for p in body["parameters"] if p["ask"]]
		fixed = [p["label"] for p in body["parameters"] if not p["ask"]]
		detail = f" I'll ask for {', '.join(asks)} each time." if asks else (f" Say “with …” to change {fixed[-1]}." if fixed else "")
		self.say(f"Saved “{body['name']}”: {len(body['steps'])} step{'s' if len(body['steps']) != 1 else ''}.{detail} Say “run {body['name']} workflow” to repeat it.", "result")

	async def _run_tool_workflow(self, workflow: dict, value: str) -> None:
		steps, problem = workflows.fill(workflow, value)
		if problem:
			self.say(problem)
			return
		self.say(f"Running “{workflow['name']}”: {len(steps)} step{'s' if len(steps) != 1 else ''}. I check each one before the next.")
		for index, (tool, args) in enumerate(steps, 1):
			result = await self.assistant.run_step(tool, args)
			if not result.get("ok"):
				self.say(f"I stopped at step {index} of {len(steps)} ({tool.replace('_', ' ')}): {result.get('say') or 'it did not work'} Nothing after it ran.", "error")
				return
			if result.get("say") and index == len(steps):
				self.say(result["say"], "result", private=bool(result.get("private")))
		await asyncio.to_thread(self.store.mark_workflow_success, workflow["workflow_id"])

	async def run_workflow(self, name: str, value: str = "") -> None:
		workflows_saved = await asyncio.to_thread(self.store.workflows)
		if not workflows_saved:
			self.say("You haven't saved any workflows yet.")
			return
		named = {" ".join(wf["name"].casefold().split()) for wf in workflows_saved}
		if not value and " with " in name and " ".join(name.casefold().split()) not in named:  # said to Gemini Live as one phrase
			name, value = name.split(" with ", 1)
		workflow = workflows.find(workflows_saved, name)
		if workflow is None:
			names = ", ".join(f"“{wf['name']}”" for wf in workflows_saved[:5])
			self.say(f"I don't have a workflow called “{name}”. You have {names}.")
			return
		if workflow["body"].get("kind") == "tools":
			await self._run_tool_workflow(workflow, value)
			return
		start_url = workflow["body"].get("start_url")
		current = self._selected_target
		if start_url and (current is None or origin_of(current.get("url", "")) != origin_of(start_url) or "/apply" not in current.get("url", "")):
			if self.gate.domain_blocked(start_url):
				self.say("That workflow's site isn't allowed any more.", "error")
				return
			try:
				target_id = await self.browser.open_url(start_url)
			except (BrowserUnavailable, CDPError) as error:
				self.say(str(error), "error")
				return
			await asyncio.sleep(0.8)
			self._selected_target = {"targetId": target_id, "url": start_url}
		self.say(f"Running “{workflow['name']}”. I'll check each step as I go.")
		await self.start_form_task(f"workflow: {workflow['name']}", workflow=workflow)

	async def where_is(self, query: str) -> None:
		target = self._selected_target
		if target and not self.gate.capability_missing(target.get("url", ""), "inspect") and query:
			try:
				found = await self.browser.find(target["targetId"], query)
				metrics = await self.browser.metrics(target["targetId"])
			except (BrowserUnavailable, CDPError, asyncio.TimeoutError):
				found, metrics = None, None
			if found and is_window(target["targetId"]):
				r = found["bounds"]
				self._emit(EventType.highlight, {"screen_rect": {"x": r["x"], "y": r["y"], "w": r["width"], "h": r["height"]}, "label": found["text"], "style": "point"})
				self.say(f"It's here: “{found['text']}”.", "result", private=True)
				return
			if found and metrics and found.get("confidence", 0) >= 0.5:
				self._emit(
					EventType.highlight,
					{"rect": found["bounds"], "metrics": metrics.model_dump(), "label": found["text"], "style": "point", "element_id": found["element_id"]},
				)
				self.say(f"It's here: “{found['text']}”.", "result")
				return
		if await self._find_by_ocr(query):
			return
		if self._vision_ready():
			# Native apps: the shell captures the original window (Yuna's own overlay is excluded) for the vision model.
			self._emit(EventType.notice, {"kind": "need_screen", "query": query})
			return
		self.say(f"I couldn't find “{query}” on this page. Finding things in other apps needs a vision model: choose one in Settings → AI.")

	async def _find_by_ocr(self, query: str) -> bool:
		"""Read the user's window with Windows' own OCR (on this PC) and point at the matching text, if it's there."""
		desktop = getattr(self.assistant, "desktop", None)
		if not query or desktop is None or not desktop.available:
			return False
		hwnd = int((self.assistant.context.foreground or {}).get("hwnd") or 0)
		try:
			result = await desktop.call("ocr.read", hwnd=hwnd) if hwnd else await desktop.call("ocr.read")
		except Exception as error:  # noqa: BLE001 - OCR is an optional fast path; the vision model is next
			log.info("ocr unavailable: %s", error)
			return False
		found = ocr_match(query, (result or {}).get("lines", []))
		if not found:
			return False
		rect = {key: int(found[key]) for key in ("x", "y", "w", "h")}
		self._emit(EventType.highlight, {"screen_rect": rect, "label": found["text"], "style": "point"})
		self.say(f"It's here: “{found['text']}”.", "result")
		return True

	async def locate_on_screen(self, query: str, image_png: bytes, display: dict) -> None:
		if not self._vision_ready():
			return
		async with self.busy("Looking at your screen"):
			box = await self.brain.locate(image_png, query)
		if not box or box.get("confidence", 0) < 0.6:
			self.say(f"I can't see “{query}” clearly on screen, so I won't guess.")
			return
		self._emit(EventType.highlight, {"screen_box": box, "display": display, "label": box.get("label", query), "style": "point"})
		self.say(f"Here's {box.get('label', query)}.", "result")

	async def open_request(self, text: str, task: Task | None) -> None:
		if not (self.brain and self.brain.available):
			reason = getattr(self.brain, "unavailable_reason", "") or "No reasoning model is set up yet."
			self.say(f"{reason} Meanwhile I can fill a form, find something on the page, or follow your corrections.")
			return
		context = ""
		target = self._selected_target
		if target:
			with contextlib.suppress(Exception):
				observation = await self.browser.observe(target["targetId"])
				context = f"Page: {observation.title} — {observation.heading}. Errors shown: {'; '.join(observation.errors) or 'none'}."
		async with self.busy("Thinking"):
			reply = await self.brain.answer(text, context, self.describe_status())
		self.say(reply, "result")


# Yuna's voice and visibility: told to the shell, which owns the speakers and windows. None of these touch the task.
VOICE_UI = {
	"speech_mute": {"action": "speech_mute"},
	"speech_unmute": {"action": "speech_unmute"},
	"ui_hide": {"action": "hide", "to": "hidden"},
	"ui_shadow": {"action": "hide", "to": "tiny"},
	"ui_arise": {"action": "show"},
}


def is_demo_page(url: str | None) -> bool:
	"""The fictional demo person is only for the fictional demo sites on this PC, never for a real form."""
	return (urlsplit(url or "").hostname or "") in ("localhost", "127.0.0.1", "host.docker.internal")


def _same_text(kind: FieldKind, shown: str, wanted: str) -> bool:
	"""Whether a box holds what was entered. Phone and number boxes may add their own spaces, dashes and commas."""
	if shown.strip() == wanted.strip():
		return True
	if kind == FieldKind.number:
		try:
			return float(shown.replace(",", "").replace(" ", "")) == float(wanted.replace(",", "").replace(" ", ""))
		except ValueError:
			return False
	if kind == FieldKind.tel:
		has, want = (re.sub(r"\D", "", v) for v in (shown, wanted))
		return bool(want) and (has == want or (len(want) >= 7 and len(has) - len(want) <= 3 and has.endswith(want)))  # the box may add a country code
	return normalize(shown) == normalize(wanted) and len(shown.strip()) == len(wanted.strip())


def spell_reference(reference: str) -> str:
	"""Read a reference so it's understandable aloud: 'YU-48213' -> 'Y U, 4 8 2 1 3'."""
	return ", ".join(" ".join(part) for part in reference.split("-"))


def build_workflow(task: Task) -> dict:
	"""A reusable, parameterized description of the task: structure and semantics, never values or coordinates."""
	steps: dict[str, list[dict]] = {}
	for task_field in task.fields.values():
		steps.setdefault(task_field.step or "form", []).append(
			{
				"label": task_field.label,
				"kind": task_field.kind.value,
				"required": task_field.required,
				"profile_key": task_field.profile_key,
				"asks_user": bool(task_field.source and task_field.source.startswith("user")),
			}
		)
	origin = origin_of(task.target_url)
	name = re.sub(r"\s+", " ", task.goal if task.goal.startswith("workflow:") is False else task.goal.split(":", 1)[1]).strip()
	page_name = task.target_url.rstrip("/").rsplit("/", 1)[-1] or "form"
	return {
		"name": f"{page_name.replace('-', ' ')} form",
		"intended_outcome": "Form submitted and a reference shown on the page",
		"start_url": task.target_url,
		"permitted_domains": [origin],
		"required_inputs": [field["label"] for fields in steps.values() for field in fields if field["asks_user"]],
		"steps": [{"step": step, "fields": fields} for step, fields in steps.items()],
		"permissions": {"submit": "needs explicit approval each run", "profile_disclosure": [origin]},
		"verification": {"receipt": "page shows a reference number"},
		"source_goal": name[:80],
		"version": 1,
	}


def leaks_values(body: dict, values: set[str]) -> bool:
	import json

	text = json.dumps(body).lower()
	return any(len(value) > 2 and value.lower() in text for value in values)


AsyncHandler = Callable[[ClientCommand], Awaitable[None]]
