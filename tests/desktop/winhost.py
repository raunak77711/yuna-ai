"""Drive yuna-winhost directly (the same JSON-lines protocol the Electron shell uses).

    python tests/desktop/winhost.py '{"cmd":"volume.get"}' '{"cmd":"media.status"}'

Each argument is one request; results print as they arrive. Used for the desktop-layer checks in docs/validation.md.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "apps/desktop/native/winhost/bin/Release/net10.0-windows10.0.19041.0/yuna-winhost.exe"


class WinHost:
	def __init__(self) -> None:
		self.proc = subprocess.Popen([str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
		self.ready = json.loads(self.proc.stdout.readline())
		self.counter = 0

	def call(self, cmd: str, **args):
		self.counter += 1
		rid = f"t{self.counter}"
		started = time.perf_counter()
		self.proc.stdin.write(json.dumps({"id": rid, "cmd": cmd, "args": args}) + "\n")
		self.proc.stdin.flush()
		while True:
			message = json.loads(self.proc.stdout.readline())
			if message.get("id") == rid:
				message["ms"] = round((time.perf_counter() - started) * 1000)
				return message

	def close(self) -> None:
		self.proc.stdin.close()
		self.proc.wait(5)


if __name__ == "__main__":
	host = WinHost()
	print("ready", host.ready)
	# Requests come one per line on stdin (PowerShell 5.1 mangles quotes in native arguments).
	limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
	for raw in sys.stdin.read().splitlines():
		if not raw.strip():
			continue
		request = json.loads(raw.lstrip("\N{BYTE ORDER MARK}"))
		reply = host.call(request.pop("cmd"), **request.get("args", {}))
		print(json.dumps(reply, ensure_ascii=False)[:limit])
	host.close()
