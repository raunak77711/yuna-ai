"""Permission enforcement outside the model, immediately before execution.

Every browser mutation goes through PermissionGate.authorize(). Model output, page text and replayed events cannot
grant anything here: approvals are created by the controller and granted only by a client command that names a
pending approval id, while that approval still matches the task revision, target and parameters it was issued for.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

os.environ.setdefault("BROWSER_USE_SETUP_LOGGING", "false")
from browser_use.domains import DomainRules  # noqa: E402  (reused from the vendored Browser Use 1.0.11)

from .contracts import TERMINAL_STATUSES, Action, ActionKind, ApprovalRequest, Task, TaskStatus, now_ms
from .sites import LOOK, SiteAccess, site_host

CAPABILITY = {
	ActionKind.navigate: "navigate",
	ActionKind.scroll: "scroll",
	ActionKind.click: "click",
	ActionKind.key: "click",
	ActionKind.fill: "fill",
	ActionKind.select: "fill",
	ActionKind.check: "fill",
	ActionKind.upload: "upload",
	ActionKind.submit: "submit",
}
APP = "app://"  # an app window (surfaces.py); anything else that isn't http(s) stays refused
SCROLL_KEYS = {"arrow_down", "arrow_up", "page_down", "page_up"}


def origin_of(url: str) -> str:
	parts = urlsplit(url)
	return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""


def params_hash(values: dict[str, str]) -> str:
	"""Stable digest of the material parameters an approval covers (field values, amount, destination)."""
	canonical = json.dumps(sorted((key, str(value)) for key, value in values.items()), separators=(",", ":"))
	return hashlib.sha256(canonical.encode()).hexdigest()[:24]


@dataclass
class Decision:
	allowed: bool
	reason: str = ""


class PermissionGate:
	def __init__(self, allowed_domains: list[str], sites: SiteAccess | None = None) -> None:
		self.rules = DomainRules.of(allowed_domains)
		self.sites = sites
		self._executed_action_ids: set[str] = set()

	def domain_blocked(self, url: str) -> str | None:
		"""Why Yuna may not act on this page at all: not a web page, or a site that was never allowed."""
		if url.startswith(APP):
			return None  # an app on this PC, worked because the owner asked; Settings → Permissions switches it off
		if not url.startswith(("http://", "https://")):
			return f"Yuna only acts on web pages, not {url[:40]!r}"
		if self.sites is not None and self.sites.blocked(url):
			return f"you blocked {site_host(url)}"
		reason = self.rules.blocked(url)
		if reason and self.sites is not None and self.sites.capabilities(url):
			return None
		return reason

	def capability_missing(self, url: str, capability: str) -> str | None:
		"""Why this kind of action isn't permitted on this page, or None."""
		if url.startswith(APP):
			return None  # what it does is still checked: consequential buttons need their own approval below
		if not url.startswith(("http://", "https://")):
			return f"Yuna only acts on web pages, not {url[:40]!r}"
		if self.sites is not None and self.sites.blocked(url):
			return f"you blocked {site_host(url)}"
		reason = self.rules.blocked(url)
		if not reason:
			return None
		if self.sites is None:
			return None if capability in LOOK else reason
		if self.sites.allows(url, capability):
			return None
		return f"you haven't allowed Yuna to {capability} on {site_host(url)}"

	def authorize(self, action: Action, task: Task, page_url: str, current_params_hash: str | None = None) -> Decision:
		# 1. Stale work: a superseded or cancelled generation can never execute, even if it was already queued.
		if action.execution_generation != task.execution_generation:
			return Decision(False, "superseded: the task changed after this action was planned")
		if action.task_revision != task.revision:
			return Decision(False, "superseded: planned for an older revision of the task")
		if task.status in TERMINAL_STATUSES or task.status == TaskStatus.paused:
			return Decision(False, f"task is {task.status.value}")
		# 2. Replays: an action id executes at most once.
		if action.action_id in self._executed_action_ids:
			return Decision(False, "duplicate action id")
		# 3. Target: Yuna stays on the tab the task was bound to, on an allowed origin.
		if task.target_id and action.target_id != task.target_id:
			return Decision(False, "action targets a different tab than the task")
		# Arrow and page keys only move the view; every other key can activate or send something.
		capability = "scroll" if action.kind == ActionKind.key and action.value in SCROLL_KEYS else CAPABILITY[action.kind]
		blocked = self.capability_missing(page_url, capability)
		if blocked:
			return Decision(False, blocked)
		# 4. Disclosure: profile data is only typed into the origin the task started on.
		if action.discloses_profile_data and origin_of(page_url) != origin_of(task.target_url):
			return Decision(False, "profile data may only be entered on the page the task started on")
		# 5. Consequential actions need a matching, live, granted approval.
		if action.consequential or action.kind == ActionKind.submit:
			approval = task.approval
			if approval is None or approval.approval_id != action.approval_id:
				return Decision(False, "needs approval")
			# Declaration ticks are part of the approved submission; the button itself must be the approved one.
			element = action.element_id if action.kind == ActionKind.submit else approval.target_element
			problem = approval_problem(approval, task, page_url, element, current_params_hash)
			if problem:
				return Decision(False, problem)
		return Decision(True)

	def record_executed(self, action: Action) -> None:
		self._executed_action_ids.add(action.action_id)


def approval_problem(
	approval: ApprovalRequest, task: Task, page_url: str, element_id: str, current_params_hash: str | None
) -> str | None:
	if approval.state != "granted":
		return f"approval is {approval.state}"
	if approval.task_id != task.task_id or approval.task_revision != task.revision:
		return "approval was for a different revision of the task"
	if approval.expires_at < now_ms():
		return "approval expired"
	if approval.target_origin != origin_of(page_url):
		return "approval was for a different site"
	if approval.target_element != element_id:
		return "approval was for a different button"
	if current_params_hash is not None and current_params_hash != approval.params_hash:
		return "the details changed after approval"
	return None
