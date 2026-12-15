"""Posting, sending, buying: one yes, bound to this page, these values and this button, then exactly one click that is
checked afterwards and never repeated. Each case drives the real controller with a scripted page and a real approval
command, and asserts what was (and was not) clicked."""

import asyncio

import pytest

from test_integrity import rig, until  # noqa: F401 - rig is a fixture
from yuna_agent.contracts import ClientCommand, TaskStatus

GOOD = "http://localhost:8088/apply"


class Flow:
	"""One approve_and_click call over the rig's scripted browser."""

	def __init__(self, rig, *, url=GOOD, values=None, after=None, verified=True):
		self.controller, self.browser, *_ = rig
		self.urls = [url]
		self.values = [values if values is not None else {"text": "Hello world"}]
		self.after = after  # what material() returns once the owner has said yes (None: the same as before)
		self.verified, self.looked, self.verify_calls = verified, 0, 0

		async def current_url(target_id):
			return self.urls[0]

		self.browser.current_url = current_url
		object.__setattr__(self.controller.settings, "approval_ttl_seconds", 1)  # Settings is frozen; a short window keeps the timeout test quick

	async def material(self):
		self.looked += 1
		if self.values[0] is None:
			return None
		if self.after is not None and self.looked > 1:
			return self.after
		return dict(self.values[0])

	async def verify(self):
		self.verify_calls += 1
		return self.verified

	def start(self):
		return asyncio.create_task(self.controller.approve_and_click(
			goal="Post to the page", target_id="t1", element_id="submit", label="Post", question="Post this?",
			summary=[("Text", "Hello world")], material=self.material, verify=self.verify, done="Posted.",
		))

	async def waiting(self):
		await until(lambda: self.controller._waiting_for == "approval")
		return self.controller.task.approval

	async def say(self, approval_id, approve):
		await self.controller.handle_command(ClientCommand(type="approval", approval_id=approval_id, approve=approve, input_mode="keyboard"))

	def clicks(self):
		return [m for m in self.browser.mutations if m == ("click", "submit")]


async def test_a_yes_clicks_once_checks_the_result_and_reports_done(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	approval = await flow.waiting()
	await flow.say(approval.approval_id, True)
	assert await asyncio.wait_for(run, 5) == "done"
	assert len(flow.clicks()) == 1 and flow.verify_calls == 1
	assert flow.controller.task.status == TaskStatus.completed and flow.controller.task.outcome == "Posted."


async def test_a_no_sends_nothing(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	approval = await flow.waiting()
	await flow.say(approval.approval_id, False)
	assert await asyncio.wait_for(run, 5) == "denied"
	assert flow.clicks() == [] and flow.verify_calls == 0
	assert flow.controller.task.status == TaskStatus.cancelled and "Nothing was sent" in flow.controller.task.status_detail


async def test_no_answer_in_time_sends_nothing(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	await flow.waiting()
	assert await asyncio.wait_for(run, 5) == "expired"
	assert flow.clicks() == [] and flow.controller.task.status == TaskStatus.cancelled


async def test_somebody_elses_approval_id_does_not_grant_it(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	approval = await flow.waiting()
	await flow.say("apr_forged000000", True)  # a yes for a different approval
	assert not run.done() and flow.clicks() == []
	await flow.say(approval.approval_id, False)
	assert await asyncio.wait_for(run, 5) == "denied" and flow.clicks() == []


async def test_what_will_be_sent_changing_after_the_yes_cancels_it(rig):  # noqa: F811
	flow = Flow(rig, after={"text": "Hello world, and now some other words"})
	run = flow.start()
	approval = await flow.waiting()
	await flow.say(approval.approval_id, True)
	assert await asyncio.wait_for(run, 5) == "changed"
	assert flow.clicks() == [] and "changed after you approved" in flow.controller.task.status_detail


async def test_the_page_moving_to_another_site_after_the_yes_cancels_it(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	approval = await flow.waiting()
	flow.urls[0] = "http://localhost:9999/elsewhere"  # same host, another origin
	await flow.say(approval.approval_id, True)
	assert await asyncio.wait_for(run, 5) == "changed" and flow.clicks() == []


async def test_a_click_that_cannot_be_confirmed_is_never_pressed_a_second_time(rig):  # noqa: F811
	flow = Flow(rig, verified=False)
	run = flow.start()
	approval = await flow.waiting()
	await flow.say(approval.approval_id, True)
	assert await asyncio.wait_for(run, 5) == "unconfirmed"
	assert len(flow.clicks()) == 1  # exactly one press, and no retry
	task = flow.controller.task
	assert task.status == TaskStatus.outcome_unknown and "won't press it again" in task.status_detail


async def test_a_site_that_was_never_allowed_is_refused_before_anything_is_read(rig):  # noqa: F811
	flow = Flow(rig, url="https://evil.example/post")
	assert await asyncio.wait_for(flow.start(), 5) == "refused"
	assert flow.looked == 0 and flow.clicks() == []


async def test_nothing_to_send_means_nothing_is_asked(rig):  # noqa: F811
	flow = Flow(rig, values=None)
	flow.values = [None]
	assert await asyncio.wait_for(flow.start(), 5) == "changed"
	assert flow.controller.task is None or flow.controller.task.approval is None
	assert flow.clicks() == []


async def test_stopping_while_it_waits_for_the_yes_sends_nothing(rig):  # noqa: F811
	flow = Flow(rig)
	run = flow.start()
	await flow.waiting()
	await flow.controller.control("stop")
	assert await asyncio.wait_for(run, 5) in ("cancelled", "denied") and flow.clicks() == []
