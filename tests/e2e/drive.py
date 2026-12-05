"""End-to-end scenario driver: speaks to the agent's WebSocket exactly like the desktop shell (finalized text
utterances), prints the event stream, and checks the outcome with the fixture verifier.

Runs inside the agent container (it has the dependencies):
  docker compose exec -T agent python - college < tests/e2e/drive.py
Uses the real managed Chrome on the host and the real fixture site. Scenarios college/volunteer/stop need no model;
`gemini` needs a configured key (open question + a correction only Gemini can place).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx
import websockets

SCENARIO = sys.argv[1] if len(sys.argv) > 1 else "college"
TOKEN = os.environ["YUNA_LOCAL_TOKEN"]
started = time.monotonic()


def stamp() -> str:
	return f"{time.monotonic() - started:6.2f}s"


URLS = {
	"college": "http://localhost:8088/college/apply",
	"volunteer": "http://localhost:8088/volunteer/signup",
	"stop": "http://localhost:8088/college/apply",
	"gemini": "http://localhost:8088/college/apply",
}


async def fresh_page() -> None:
	"""Test setup only: open the scenario page in a new tab of the managed browser and focus it."""
	from yuna_agent.browser.session import BrowserSession

	browser = BrowserSession(os.environ.get("YUNA_BROWSER_CDP_HOST", "host.docker.internal"), 9333)
	for target in await browser.page_targets():
		if ":8088/" in target.get("url", ""):
			await browser.cdp.send("Target.closeTarget", {"targetId": target["targetId"]})
	target_id = await browser.open_url(URLS[SCENARIO])
	await browser.cdp.send("Target.activateTarget", {"targetId": target_id})
	await asyncio.sleep(1.0)
	await browser.close()


async def main() -> int:
	await fresh_page()
	async with websockets.connect("ws://127.0.0.1:8765/ws", max_size=None) as socket:
		await socket.send(json.dumps({"type": "auth", "token": TOKEN}))
		said: list[str] = []
		state: dict = {}
		done = asyncio.Event()

		async def reader():
			async for raw in socket:
				event = json.loads(raw)
				kind, payload = event["event_type"], event["payload"]
				if kind == "say":
					said.append(payload["text"])
					print(f"{stamp()} YUNA[{payload['kind']}] {payload['text']}")
				elif kind == "task_updated" and payload.get("task"):
					task = payload["task"]
					if task["status"] != state.get("status") or task["revision"] != state.get("revision"):
						print(f"{stamp()} task status={task['status']} rev={task['revision']} gen={task['execution_generation']} :: {task['status_detail']}")
					state.update(task)
					if task["status"] in ("completed", "failed", "cancelled", "outcome_unknown", "blocked"):
						done.set()
				elif kind == "highlight":
					print(f"{stamp()} highlight[{payload['style']}] {payload['label']!r} rect={ {k: round(v) for k, v in payload['rect'].items()} }")
				elif kind in ("notice", "error"):
					print(f"{stamp()} {kind}: {payload}")

		reader_task = asyncio.create_task(reader())

		async def send(**command):
			await socket.send(json.dumps(command))

		async def wait_for(predicate, timeout=30.0, label=""):
			deadline = time.monotonic() + timeout
			while time.monotonic() < deadline:
				if predicate():
					return True
				await asyncio.sleep(0.05)
			print(f"{stamp()} TIMEOUT waiting for {label}")
			return False

		async def user(text: str):
			print(f"{stamp()} USER  {text}")
			await send(type="utterance", text=text, input_mode="voice")

		await send(type="activate")
		await asyncio.sleep(0.3)
		if SCENARIO == "college":
			await user("Hey Yuna, help me complete this application using my student profile.")
			await wait_for(lambda: state.get("status") == "needs_input", 60, "first question")
			# The signature moment: answer the question and correct an earlier choice in one breath.
			await send(type="control", control="hold")
			await user("Computer Science. Actually, choose the spring intake.")
			await wait_for(lambda: state.get("status") == "needs_approval", 60, "approval request")
			await user("What are you doing?")
			await asyncio.sleep(0.4)
			await user("Yes, submit it.")
		elif SCENARIO == "volunteer":
			await user("Fill this form using my profile.")
			for answer in ("Saturday morning", "+1 555 0199"):
				if not await wait_for(lambda: state.get("status") == "needs_input", 60, "question"):
					break
				asked = (state.get("question") or {}).get("question_id")
				await user(answer)
				# Taken when Yuna moves on: either no longer asking, or already asking the next question.
				await wait_for(lambda: state.get("status") != "needs_input" or (state.get("question") or {}).get("question_id") != asked, 10, "answer taken")
			await wait_for(lambda: state.get("status") == "needs_approval", 60, "approval")
			await user("Yes")
		elif SCENARIO == "stop":
			await user("Fill this form using my profile.")
			await asyncio.sleep(1.2)
			await user("Stop.")
		elif SCENARIO == "gemini":
			# Needs Gemini: an open question, and a correction worded so the local router can't place it.
			await user("Fill this form using my profile.")
			await wait_for(lambda: state.get("status") == "needs_input", 60, "first question")
			await user("Computer Science")
			await wait_for(lambda: state.get("status") == "needs_approval", 60, "approval request")
			revision = state.get("revision")
			asked_at = len(said)
			await user("What is this website for?")
			await wait_for(lambda: len(said) > asked_at, 15, "open answer")
			await user("Actually, I'd rather begin in the second semester instead.")
			await wait_for(lambda: state.get("status") == "needs_approval" and state.get("revision") != revision, 30, "re-approval after correction")
			await user("Yes, submit it.")
		await asyncio.wait_for(done.wait(), 90)
		await asyncio.sleep(0.5)
		reader_task.cancel()

	print(f"{stamp()} FINAL status={state.get('status')} outcome={state.get('outcome')!r}")
	kind = {"college": "college", "volunteer": "volunteer", "stop": "college", "gemini": "college"}[SCENARIO]
	submissions = httpx.get(f"http://fixtures:8080/api/_verifier/{kind}").json()
	print(f"verifier: {len(submissions)} {kind} submission(s)")
	if submissions:
		last = submissions[-1]
		print("verifier last:", {k: last.get(k) for k in ("first_name", "given_name", "major", "intake", "shift", "emergency_phone", "dob", "reference")})
	return 0


sys.exit(asyncio.run(main()))
