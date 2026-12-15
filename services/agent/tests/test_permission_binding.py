"""An approval is for one exact thing: this task revision, this site, this button, these details, once, soon. Each case
changes one thing about an otherwise valid approved submission and expects the gate to refuse it for that reason."""

import pytest

from yuna_agent.contracts import Action, ActionKind, ApprovalRequest, Task, TaskStatus, now_ms
from yuna_agent.permissions import APP, PermissionGate, origin_of

PAGE = "http://localhost:8088/apply"


def setup(**approval_changes):
	approval = ApprovalRequest(
		approval_id="apr_1", task_id="task_1", task_revision=1, action_kind="submit", target_origin=origin_of(PAGE),
		target_element="btn_submit", params_hash="hash-1", summary=[("Name", "Mira")], expires_at=now_ms() + 60_000, state="granted",
	)
	approval = approval.model_copy(update=approval_changes)
	task = Task(task_id="task_1", kind="form_fill", goal="apply", target_id="tab_1", target_url=PAGE, approval=approval)
	action = Action(task_id="task_1", task_revision=1, execution_generation=1, kind=ActionKind.submit, target_id="tab_1", element_id="btn_submit", approval_id="apr_1")
	return PermissionGate(["localhost", "other.test"]), action, task


def test_a_matching_granted_approval_lets_the_submission_through_once():
	gate, action, task = setup()
	assert gate.authorize(action, task, PAGE, "hash-1").allowed
	gate.record_executed(action)
	again = gate.authorize(action, task, PAGE, "hash-1")
	assert not again.allowed and "duplicate" in again.reason  # the same click can never run twice


@pytest.mark.parametrize(
	"changes, reason",
	[
		({"state": "pending"}, "approval is pending"),
		({"state": "denied"}, "approval is denied"),
		({"state": "expired"}, "approval is expired"),
		({"state": "superseded"}, "approval is superseded"),
		({"expires_at": now_ms() - 1}, "approval expired"),
		({"task_id": "task_other"}, "different revision"),
		({"task_revision": 7}, "different revision"),
		({"target_origin": "http://other.test"}, "different site"),
		({"target_element": "btn_other"}, "different button"),
		({"params_hash": "hash-OLD"}, "details changed"),
	],
)
def test_an_approval_that_is_not_exactly_for_this_action_is_refused(changes, reason):
	gate, action, task = setup(**changes)
	decision = gate.authorize(action, task, PAGE, "hash-1")
	assert not decision.allowed and reason in decision.reason, decision


def test_no_approval_or_somebody_elses_approval_never_submits():
	gate, action, task = setup()
	assert gate.authorize(action.model_copy(update={"approval_id": "apr_forged"}), task, PAGE, "hash-1").reason == "needs approval"
	assert gate.authorize(action.model_copy(update={"approval_id": None}), task, PAGE, "hash-1").reason == "needs approval"
	assert gate.authorize(action, task.model_copy(update={"approval": None}), PAGE, "hash-1").reason == "needs approval"


def test_the_same_approval_does_not_carry_over_to_another_page_or_button():
	gate, action, task = setup()
	elsewhere = gate.authorize(action, task, "http://other.test/apply", "hash-1")  # an allowed site, but not the approved one
	assert not elsewhere.allowed and "different site" in elsewhere.reason
	other_button = gate.authorize(action.model_copy(update={"element_id": "btn_delete"}), task, PAGE, "hash-1")
	assert not other_button.allowed and "different button" in other_button.reason


@pytest.mark.parametrize("status", [TaskStatus.paused, TaskStatus.cancelled, TaskStatus.completed, TaskStatus.partially_completed, TaskStatus.failed, TaskStatus.outcome_unknown])
def test_a_task_that_is_not_running_does_nothing(status):
	gate, action, task = setup()
	assert not gate.authorize(action, task.model_copy(update={"status": status}), PAGE, "hash-1").allowed


def test_work_planned_for_an_older_revision_or_another_tab_is_refused():
	gate, action, task = setup()
	assert "older revision" in gate.authorize(action.model_copy(update={"task_revision": 0}), task, PAGE, "hash-1").reason
	assert "different tab" in gate.authorize(action.model_copy(update={"target_id": "tab_other"}), task, PAGE, "hash-1").reason


def test_pages_that_are_not_allowed_web_pages_are_refused_outright():
	gate, *_ = setup()
	assert gate.domain_blocked(APP + "notepad") is None  # an app the owner asked about
	assert "only acts on web pages" in gate.domain_blocked("file:///C:/Users/me/secret.txt")
	assert "only acts on web pages" in gate.domain_blocked("javascript:alert(1)")
	assert gate.domain_blocked("https://evil.example/login")  # not on the allowed list
	assert gate.domain_blocked("http://localhost:8088/apply") is None
