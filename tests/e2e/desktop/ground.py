"""Live check of grounded visual control on this PC: the real winhost, Windows OCR, the geometry mapping, the guarded
click and the after-check, against a custom-drawn window whose buttons UI Automation can't see (canvas.ps1).

    python tests/e2e/desktop/ground.py        (run with the agent's Python; needs a desktop session)

Passes only if the log written by the window itself says the right painted button was clicked.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "services/agent"), str(ROOT / "tests/desktop")]

from winhost import WinHost  # noqa: E402
from yuna_agent.desktop import DesktopError  # noqa: E402
from yuna_agent.operate import Operator  # noqa: E402


class Desktop:
	def __init__(self, host: WinHost) -> None:
		self.host = host

	async def call(self, cmd: str, timeout: float = 0, **args):
		reply = await asyncio.to_thread(self.host.call, cmd, **args)
		if not reply["ok"]:
			raise DesktopError(reply["error"])
		return reply["result"]


class Assistant:
	def __init__(self, desktop) -> None:
		self.desktop, self.brain, self.controller, self.confirmations = desktop, None, None, None


async def main() -> int:
	log = Path(tempfile.mkdtemp()) / "canvas.log"
	title = f"Yuna Canvas Test {int(time.time())}"
	app = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_name("canvas.ps1")), "-Title", title, "-Log", str(log)])
	host = WinHost()
	try:
		desktop = Desktop(host)
		hwnd = 0
		for _ in range(60):
			await asyncio.sleep(0.25)
			window = next((w for w in (await desktop.call("windows.list"))["windows"] if w["title"] == title), None)
			if window:
				hwnd = window["hwnd"]
				break
		if not hwnd:
			print("FAIL: the test window never appeared")
			return 1
		await asyncio.sleep(0.8)  # first paint
		operator = Operator(Assistant(desktop))
		results = []
		for name in ("Open Garden", "ring bell"):
			started = time.perf_counter()
			outcome = await operator.operate(hwnd, name, sight=False)
			results.append((name, outcome, round((time.perf_counter() - started) * 1000)))
		await asyncio.sleep(0.3)
		clicked = [line.split("|", 1)[1] for line in log.read_text(encoding="utf-8").splitlines() if line.startswith("clicked|")]
		missed = [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith("missed|")]
		for name, outcome, ms in results:
			print(f"{name!r}: ok={outcome.ok} how={outcome.how} changed={outcome.changed} {ms} ms; {outcome.say}")
		print("window log:", clicked, missed)
		# Scrolling a point it was shown is guarded like a click: refused if the window is not where it was seen.
		grab = await operator.grab(hwnd, picture=False)
		refused = False
		try:
			await desktop.call("mouse", action="scroll", x=grab.x + 50, y=grab.y + 50, amount=-1, expect_hwnd=hwnd, expect_rect={"x": grab.x + 400, "y": grab.y, "w": grab.w, "h": grab.h})
		except DesktopError as error:
			refused = True
			print("stale scroll refused:", error)
		await desktop.call("mouse", action="scroll", x=grab.x + 50, y=grab.y + 50, amount=-1, **grab.expect())
		print("aimed scroll in the right place: accepted")
		ok = clicked == ["Open Garden", "Ring Bell"] and not missed and all(o.ok and o.changed for _, o, _ in results) and refused
		print("PASS" if ok else "FAIL")
		return 0 if ok else 1
	finally:
		with_close = next((w for w in host.call("windows.list")["result"]["windows"] if w["title"] == title), None)
		if with_close:
			host.call("windows.close", hwnd=with_close["hwnd"])
		host.close()
		try:
			app.wait(5)
		except subprocess.TimeoutExpired:
			app.kill()


if __name__ == "__main__":
	sys.exit(asyncio.run(main()))
