"""Prints what Yuna sees in the first window whose title contains the argument."""
import sys
from host import Host
h = Host()
w = next(w for w in h.call("windows.list")["windows"] if sys.argv[1].lower() in w["title"].lower())
s = h.call("ui.snapshot", hwnd=w["hwnd"])
print(w["title"], s.get("url"))
for e in s["elements"]:
	if e.get("page") or not s.get("url"):
		print({k: v for k, v in e.items() if k not in "xywh" and k not in ("ref", "page")})
h.close()
