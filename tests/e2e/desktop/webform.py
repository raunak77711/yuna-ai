"""Fills the fictional Halden College form in the owner's own default browser through Windows UI Automation: no
extension, no debugging port, no separate profile. Needs the fixtures container. Never submits. Closes its own tab."""
import sys, time
from host import Host

URL = "http://localhost:8088/college/apply.html"
h, failed = Host(), 0


def check(name, ok, detail=""):
	global failed
	failed += not ok
	print(("ok   " if ok else "FAIL ") + name, detail)


def page(w):
	s = h.call("ui.snapshot", hwnd=w)
	return s, [e for e in s["elements"] if e.get("page")]


r = h.raw("browsers.open", url=URL)
window = r["result"]["window"]
w = window["hwnd"]
check("default browser opens the page in front", r["result"]["foreground"], f"{window['process']} {r['ms']} ms")
started = time.perf_counter()
s, items = page(w)
check("first look already has the page", len(items) > 10, f"{len(items)} elements, {round((time.perf_counter()-started)*1000)} ms")
for item in items:
	if item["role"] in ("edit", "combo_box", "radio", "checkbox", "spinner", "button"):
		print("   ", {k: v for k, v in item.items() if k not in "xywh"})


def act(name, action, value="", role=None):
	s, items = page(w)
	item = next((e for e in items if e["name"].lower().startswith(name.lower()) and e["role"] in ("edit", "combo_box", "radio", "checkbox", "button", "spinner") and (role is None or e["role"] == role)), None)
	if item is None:
		check(f"{action} {name}", False, "not found")
		return None
	r = h.raw("ui.act", ref=item["ref"], action=action, value=value)
	result = r.get("result") or {}
	check(f"{action} {name}", r["ok"] and (result.get("verified", True) is not False), f"{r['ms']} ms {r.get('error') or result}")
	return result


try:
	for arg in sys.argv[1:]:
		name, action, *value = arg.split("|")
		act(name, action, *(value or [""]))
		time.sleep(0.8 if action == "click" else 0.1)
	s, items = page(w)
	print("now:", [(e["name"], e.get("checked", e.get("value"))) for e in items if e["role"] in ("edit", "combo_box", "radio", "checkbox")])
finally:
	s = h.call("ui.snapshot", hwnd=w)
	if s.get("url", "").startswith("http://localhost:8088/"):
		h.call("windows.focus", hwnd=w)
		h.call("keys.chord", name="close_tab", hwnd=w)
		print("closed the test tab")
	h.close()
print("failed:", failed)
