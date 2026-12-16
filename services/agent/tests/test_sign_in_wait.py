"""Signing in is the owner's: Yuna only watches for the sign-in wall to go away. The wait is bounded, it ends the moment
the owner stops it, and nothing she says or publishes during it contains a credential."""

import asyncio
import json

import pytest

from test_integrity import rig, until  # noqa: F401 - rig is a fixture
from yuna_agent.contracts import TaskStatus


def waiter(controller, *, signed_in, timeout=5, poll=0.01):
	return asyncio.create_task(controller.wait_for_sign_in(
		goal="Sign in to Example", site="Example", target_id="t1", url="https://example.com/login", signed_in=signed_in, timeout=timeout, poll=poll,
	))


async def test_the_task_waits_for_the_owner_and_finishes_when_the_wall_is_gone(rig):  # noqa: F811
	controller, *_ = rig
	checks = {"n": 0}

	async def signed_in():
		checks["n"] += 1
		return checks["n"] >= 4

	run = waiter(controller, signed_in=signed_in)
	await until(lambda: controller.task is not None and controller.task.blocker == "sign_in")
	assert controller.task.status == TaskStatus.needs_input and "never see or keep your password" in controller.task.status_detail
	assert await asyncio.wait_for(run, 5) == "signed_in"
	assert controller.task.status == TaskStatus.completed and controller.task.status_detail == "Signed in to Example."
	assert checks["n"] == 4  # it looked, it did not act


async def test_waiting_forever_is_not_possible(rig):  # noqa: F811
	controller, *_ = rig

	async def never():
		return False

	run = waiter(controller, signed_in=never, timeout=0.05)
	assert await asyncio.wait_for(run, 5) == "timeout"
	assert controller.task.status == TaskStatus.cancelled and "stopped waiting" in controller.task.status_detail


async def test_stop_ends_the_wait_at_once_and_nothing_is_left_running(rig):  # noqa: F811
	controller, *_ = rig

	async def never():
		return False

	run = waiter(controller, signed_in=never, timeout=60)
	await until(lambda: controller.task is not None and controller.task.blocker == "sign_in")
	await controller.control("stop")
	assert await asyncio.wait_for(run, 5) == "cancelled"
	assert controller.task is None or controller.task.status in (TaskStatus.cancelled, TaskStatus.completed)


async def test_a_newer_request_replaces_the_wait(rig):  # noqa: F811
	controller, *_ = rig

	async def never():
		return False

	run = waiter(controller, signed_in=never, timeout=60)
	await until(lambda: controller.task is not None and controller.task.blocker == "sign_in")
	controller._replace_task(type(controller.task)(kind="answer", goal="something else"))
	assert await asyncio.wait_for(run, 5) == "cancelled"


async def test_a_wall_that_is_gone_after_the_task_was_replaced_is_not_reported_as_signed_in(rig):  # noqa: F811
	controller, *_ = rig
	gate = asyncio.Event()

	async def signed_in():
		await gate.wait()
		return True

	run = waiter(controller, signed_in=signed_in)
	await until(lambda: controller.task is not None and controller.task.blocker == "sign_in")
	controller._replace_task(type(controller.task)(kind="answer", goal="something else"))
	gate.set()
	assert await asyncio.wait_for(run, 5) == "cancelled"
	assert controller.task.kind == "answer" and controller.task.status != TaskStatus.completed


async def test_the_published_task_never_carries_a_credential(rig):  # noqa: F811
	controller, *_ = rig

	async def never():
		return False

	run = waiter(controller, signed_in=never, timeout=0.05)
	await until(lambda: controller.task is not None)
	published = json.dumps(controller.task.model_dump(mode="json") if hasattr(controller.task, "model_dump") else vars(controller.task), default=str).lower()
	assert "password" not in published.replace("never see or keep your password", "")
	await asyncio.wait_for(run, 5)
