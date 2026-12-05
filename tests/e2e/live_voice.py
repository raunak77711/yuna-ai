"""Gemini Live end-to-end: streams spoken audio over the agent WebSocket exactly like the desktop shell's live route
(16 kHz mono PCM16 in 20 ms chunks, real-time pace), and checks that Live hears it, calls Yuna's tools, and speaks
Yuna's questions and approval back. Needs a configured Gemini key and the managed browser.

Audio is supplied as base64 WAVs in the CLIPS variable (prepended by the caller); see docs/validation.md.
Runs inside the agent container:  python - < (CLIPS prelude + this file)
"""

import asyncio
import base64
import io
import json
import os
import time
import wave

import httpx
import websockets

TOKEN = os.environ["YUNA_LOCAL_TOKEN"]
started = time.monotonic()
CLIPS: dict[str, str] = globals().get("CLIPS", {})  # name -> base64 WAV (16 kHz mono PCM16)


def stamp() -> str:
	return f"{time.monotonic() - started:6.2f}s"


def pcm(name: str) -> bytes:
	with wave.open(io.BytesIO(base64.b64decode(CLIPS[name]))) as reader:
		assert reader.getframerate() == 16000 and reader.getnchannels() == 1 and reader.getsampwidth() == 2
		return reader.readframes(reader.getnframes())


async def fresh_page() -> None:
	from yuna_agent.browser.session import BrowserSession

	browser = BrowserSession(os.environ.get("YUNA_BROWSER_CDP_HOST", "host.docker.internal"), 9333)
	for target in await browser.page_targets():
		if ":8088/" in target.get("url", ""):
			await browser.cdp.send("Target.closeTarget", {"targetId": target["targetId"]})
	target_id = await browser.open_url("http://localhost:8088/college/apply")
	await browser.cdp.send("Target.activateTarget", {"targetId": target_id})
	await asyncio.sleep(1.0)
	await browser.close()


async def main() -> None:
	await fresh_page()
	async with websockets.connect("ws://127.0.0.1:8765/ws", max_size=None) as socket:
		await socket.send(json.dumps({"type": "auth", "token": TOKEN}))
		state: dict = {}
		stats = {"audio_chunks": 0, "first_audio_after_speech": None}
		yuna_said: list[str] = []
		live_state: list[str] = []
		spoke_at = [0.0]

		async def reader():
			async for raw in socket:
				event = json.loads(raw)
				kind, payload = event["event_type"], event["payload"]
				if kind == "live_audio":
					stats["audio_chunks"] += 1
					if stats["first_audio_after_speech"] is None and spoke_at[0]:
						stats["first_audio_after_speech"] = round((time.monotonic() - spoke_at[0]) * 1000)
				elif kind == "live_state":
					live_state.append(payload.get("state", ""))
					print(f"{stamp()} live: {payload}")
				elif kind == "transcript":
					role = payload.get("role")
					if role == "yuna":
						yuna_said.append(payload["text"])
					else:
						print(f"{stamp()} heard[{role}]: {payload['text']!r}")
				elif kind == "say":
					print(f"{stamp()} YUNA-APP[{payload['kind']}] {payload['text'][:110]}")
				elif kind == "task_updated" and payload.get("task"):
					task = payload["task"]
					if task["status"] != state.get("status"):
						print(f"{stamp()} task status={task['status']} rev={task['revision']} :: {task['status_detail'][:90]}")
					state.update(task)

		reader_task = asyncio.create_task(reader())

		async def speak(name: str):
			"""Real-time 20 ms chunks, then 1.2 s of silence so Live's own turn detection ends the turn."""
			data = pcm(name) + b"\x00\x00" * int(16000 * 1.2)
			print(f"{stamp()} USER speaks clip '{name}' ({len(data) / 32000:.1f}s incl. silence)")
			yuna_said.clear()
			for offset in range(0, len(data), 640):
				await socket.send(json.dumps({"type": "live_audio", "audio_b64": base64.b64encode(data[offset:offset + 640]).decode()}))
				await asyncio.sleep(0.02)
			spoke_at[0] = time.monotonic()
			stats["first_audio_after_speech"] = None

		async def wait_for(predicate, timeout, label):
			deadline = time.monotonic() + timeout
			while time.monotonic() < deadline:
				if predicate():
					return True
				await asyncio.sleep(0.05)
			print(f"{stamp()} TIMEOUT waiting for {label}")
			return False

		def spoken() -> str:
			return " ".join(yuna_said).strip()

		async def settle(quiet: float = 1.8, limit: float = 25.0):
			"""Let Live finish speaking: wait until its transcript stops growing."""
			deadline, last, last_change = time.monotonic() + limit, "", time.monotonic()
			while time.monotonic() < deadline:
				now = spoken()
				if now != last:
					last, last_change = now, time.monotonic()
				elif now and time.monotonic() - last_change > quiet:
					return
				await asyncio.sleep(0.1)

		await socket.send(json.dumps({"type": "activate"}))
		await socket.send(json.dumps({"type": "live_start"}))
		if not await wait_for(lambda: "connected" in live_state or "unavailable" in live_state, 20, "live connect"):
			return
		if "unavailable" in live_state:
			return
		await speak("fill")
		await wait_for(lambda: state.get("status") == "needs_input", 45, "question")
		await wait_for(lambda: "major" in spoken().lower(), 20, "Live speaking the question")
		print(f"{stamp()} Live said: {spoken()!r}  (first audio {stats['first_audio_after_speech']} ms after speech end)")
		await asyncio.sleep(1.5)
		await speak("major")
		await wait_for(lambda: state.get("status") == "needs_approval", 45, "approval")
		await wait_for(lambda: "submit" in spoken().lower(), 20, "Live speaking the approval")
		await settle()
		print(f"{stamp()} Live said: {spoken()!r}")
		await speak("approve")
		await wait_for(lambda: state.get("status") in ("completed", "outcome_unknown", "failed"), 45, "completion")
		await wait_for(lambda: "reference" in spoken().lower() or "submitted" in spoken().lower(), 15, "Live speaking the result")
		await settle()
		print(f"{stamp()} Live said: {spoken()!r}")
		await socket.send(json.dumps({"type": "live_stop"}))
		await asyncio.sleep(0.5)
		reader_task.cancel()
		print(f"{stamp()} FINAL status={state.get('status')} outcome={state.get('outcome')!r} live audio chunks={stats['audio_chunks']}")
	last = httpx.get("http://fixtures:8080/api/_verifier/college").json()[-1]
	print("verifier last:", {k: last.get(k) for k in ("major", "intake", "emergency_phone", "reference")})


asyncio.run(main())
