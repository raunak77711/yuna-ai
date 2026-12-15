"""Drives the real yuna-winhost over its stdio protocol, for live tests on this PC."""
import json, pathlib, queue, subprocess, sys, tempfile, threading, time

sys.stdout.reconfigure(encoding="utf-8")
ROOT = pathlib.Path(__file__).resolve().parents[3]
BIN = ROOT / "apps/desktop/native/winhost/bin/Release/net10.0-windows10.0.19041.0/yuna-winhost.exe"


class Host:
	def __init__(self, exe=None):
		self.p = subprocess.Popen([str(exe or BIN)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
		self.n, self.replies, self.events, self.waiting = 0, {}, [], {}
		threading.Thread(target=self._read, daemon=True).start()

	def _read(self):
		for line in self.p.stdout:
			message = json.loads(line)
			if message.get("id") in self.waiting:
				self.waiting.pop(message["id"]).put(message)
			elif "event" in message:
				self.events.append(message)

	def raw(self, cmd, timeout=45, **args):
		self.n += 1
		box = self.waiting[f"t{self.n}"] = queue.Queue()
		self.p.stdin.write(json.dumps({"id": f"t{self.n}", "cmd": cmd, "args": args}) + "\n")
		self.p.stdin.flush()
		started = time.perf_counter()
		reply = box.get(timeout=timeout)
		reply["ms"] = round((time.perf_counter() - started) * 1000)
		return reply

	def call(self, cmd, **args):
		reply = self.raw(cmd, **args)
		if not reply["ok"]:
			raise RuntimeError(f"{cmd}: {reply['error']}")
		return reply["result"]

	def close(self):
		self.p.stdin.close()
		self.p.wait(5)


class Form:
	"""The throwaway test app. Only ever killed by the process id started here."""

	def __init__(self, title="Yuna Test Form", dirty=False):
		self.title = title
		self.log = pathlib.Path(tempfile.mkdtemp(prefix="yuna-form-")) / "log.txt"
		command = ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(pathlib.Path(__file__).with_name("testform.ps1")), "-Title", title, "-Log", str(self.log)]
		self.p = subprocess.Popen(command + (["-Dirty"] if dirty else []), creationflags=subprocess.CREATE_NO_WINDOW)
		for _ in range(80):
			if "shown" in self.lines():
				time.sleep(0.4)
				return
			time.sleep(0.15)
		raise RuntimeError("the test form didn't open")

	def lines(self):
		for _ in range(20):
			try:
				return self.log.read_text(encoding="utf-8-sig").splitlines() if self.log.exists() else []
			except PermissionError:  # the form is writing to it this instant
				time.sleep(0.05)
		raise RuntimeError("the test form's log stayed locked")

	def hwnd(self, host):
		return next(w["hwnd"] for w in host.call("windows.list")["windows"] if w["title"] == self.title)

	def kill(self):
		if self.p.poll() is None:
			self.p.kill()
