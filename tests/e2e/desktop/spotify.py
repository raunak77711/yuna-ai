"""Live check of Spotify playback on this PC: the real winhost, the real Spotify app, Windows' own media session.

    python tests/e2e/desktop/spotify.py "Blinding Lights by The Weeknd"      (run with the agent's Python)

Passes only if Windows' media session reports Spotify playing that song after Yuna's skill says it is. Starts playing
real audio on the machine; pauses it again at the end unless --keep is given.
"""

from __future__ import annotations

import asyncio
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "services/agent"), str(ROOT / "tests/desktop")]

from winhost import WinHost  # noqa: E402
from yuna_agent.desktop import DesktopError  # noqa: E402
from yuna_agent.music import SpotifySkill  # noqa: E402
from yuna_agent.operate import Operator  # noqa: E402


class Desktop:
	available = True

	def __init__(self, host: WinHost) -> None:
		self.host = host

	async def call(self, cmd: str, timeout: float = 0, **args):
		reply = await asyncio.to_thread(self.host.call, cmd, **args)
		if not reply["ok"]:
			raise DesktopError(reply["error"])
		return reply["result"]


class Assistant:
	def __init__(self, desktop) -> None:
		self.desktop, self.brain, self.controller, self.confirmations, self.store = desktop, None, None, None, None
		self.operator = Operator(self)
		self.spoken: list[str] = []

	def say(self, text: str, kind: str = "say") -> None:
		self.spoken.append(text)
		print(f"  [{kind}] {text}")

	async def spotify_window(self):
		return next((w for w in (await self.desktop.call("windows.list"))["windows"] if w["process"].lower() == "spotify"), None)

	@asynccontextmanager
	async def busy(self, label: str):
		yield


async def main() -> int:
	query = next((a for a in sys.argv[1:] if not a.startswith("--")), "Blinding Lights by The Weeknd")
	host = WinHost()
	try:
		desktop = Desktop(host)
		assistant = Assistant(desktop)
		started = time.perf_counter()
		result = await SpotifySkill(assistant).play(query)
		print(f"skill: ok={result['ok']} in {time.perf_counter() - started:.1f}s: {result['say']}")
		await asyncio.sleep(1.0)
		status = await desktop.call("media.status")
		session = next((s for s in status.get("sessions") or [] if "spotify" in str(s.get("app", "")).lower()), {})
		print("Windows media session:", {k: session.get(k) for k in ("app", "status", "title", "artist")})
		wanted = query.lower().split(" by ")[0].strip()
		ok = bool(result["ok"] and session.get("status") == "playing" and wanted in str(session.get("title", "")).lower())
		if not ok:
			from yuna_agent.music import rank_tracks

			window = await assistant.spotify_window()
			rows = (await desktop.call("ui.snapshot", timeout=20, hwnd=window["hwnd"], max=1200))["elements"] if window else []
			print("track rows it saw (best first):", [(round(r[0], 2), r[2]) for r in rank_tracks(query, rows)][:6], f"of {len(rows)} elements")
		if not ok and not result["ok"]:
			print("NOT PLAYING: reported honestly by the skill; this is not a pass.")
		print("PASS" if ok else "FAIL")
		if ok and "--keep" not in sys.argv:
			await desktop.call("media.control", action="pause")
		return 0 if ok else 1
	finally:
		host.close()


if __name__ == "__main__":
	sys.exit(asyncio.run(main()))
