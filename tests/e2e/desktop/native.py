"""Live checks of yuna-winhost on this PC:  python tests/e2e/desktop/native.py [--open]
Uses only a throwaway test app (testform.ps1). --open also opens a temp text file and a page in the default browser."""
import pathlib, sys, time

from host import Form, Host

passed, failed = [], []


def check(name, ok, detail=""):
	(passed if ok else failed).append(name)
	print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail != "" else ""), flush=True)


h = Host()
try:
	form = Form()
	try:
		hwnd = form.hwnd(h)
		other = Form("Yuna Other Window")  # opened after, so it is in front
		try:
			r = h.raw("windows.focus", hwnd=hwnd)
			check("brings a covered window to the front", r["result"]["focused"] and h.call("foreground")["hwnd"] == hwnd, f"{r['ms']} ms")
			r = h.raw("windows.state", hwnd=other.hwnd(h), state="minimize")
			r = h.raw("windows.focus", hwnd=other.hwnd(h))
			check("restores a minimised window to the front", r["result"]["focused"], f"{r['ms']} ms")
			r = h.raw("windows.close", hwnd=other.hwnd(h))
			time.sleep(0.3)
			check("closes a window, and the app agrees", r["ok"] and r["result"]["closed"] and "closed" in other.lines(), f"{r['ms']} ms")
		finally:
			other.kill()

		h.call("windows.focus", hwnd=hwnd)
		r = h.raw("ui.snapshot", hwnd=hwnd)
		rows = r["result"]["elements"]
		by = {(e["role"], e["name"]): e for e in rows}
		check("reads every field of a form", all(k in by for k in [("edit", "Full name"), ("edit", "Email address"), ("combo_box", "Program"), ("edit", "Password"), ("radio", "Spring"), ("checkbox", "Send me news"), ("button", "Continue")]), f"{len(rows)} elements, {r['ms']} ms")
		check("marks the password box and never reads it", by[("edit", "Password")].get("password") is True and "value" not in by[("edit", "Password")])
		check("knows which question a radio button answers", by[("radio", "Spring")].get("group") == "Intake", by[("radio", "Spring")].get("group"))

		def act(key, **args):
			return h.call("ui.act", ref=by[key]["ref"], **args)

		for key, value in {("edit", "Full name"): "Asha Rai", ("edit", "Email address"): "asha@example.com", ("edit", "Phone number"): "9800000000", ("edit", "Graduation year"): "2024"}.items():
			out = act(key, action="set", value=value)
			check(f"fills {key[1]}", out["verified"], out["method"])
		out = act(("edit", "Graduation year"), action="set", value="2025")
		check("corrects one field", out["verified"] and out["value"] == "2025")
		out = act(("combo_box", "Program"), action="select", value="nursing")
		check("chooses from a dropdown", out["verified"], out.get("value"))
		out = act(("combo_box", "Program"), action="select", value="Astrology")
		check("an impossible choice returns the real options", not out["done"] and "Business" in out["options"])
		check("selects a radio button", act(("radio", "Fall"), action="check")["verified"])
		check("ticks a checkbox", act(("checkbox", "Send me news"), action="check")["verified"])
		r = h.raw("ui.act", ref=by[("edit", "Password")]["ref"], action="set", value="x")
		check("refuses to put text in a password box", not r["ok"], r.get("error"))
		act(("edit", "Notes"), action="focus")
		r = h.raw("text.type", text="typed by voice, पनि", hwnd=hwnd)
		check("types into the focused box and proves it", r["ok"] and r["result"]["verified"] is True, r)
		act(("button", "Continue"), action="focus")
		r = h.raw("text.type", text="lost", hwnd=hwnd)
		check("won't type when no text box has the cursor", not r["ok"], r.get("error"))
		act(("button", "Continue"), action="click")
		time.sleep(0.3)
		sent = next((line for line in form.lines() if line.startswith("continue|")), "")
		check("the app received exactly those values", sent == "continue|Asha Rai|asha@example.com|9800000000|2025|Nursing|Fall|True|typed by voice, पनि|0", sent)
		r = h.raw("ui.act", ref="s999.1", action="click")
		check("an old reference is refused", not r["ok"])
		time.sleep(0.4)
		check("window events arrive on their own", any(w["hwnd"] == hwnd for e in h.events for w in e.get("windows", [])), f"{len(h.events)} updates")
		h.call("keys.chord", name="start_menu")
		time.sleep(0.9)
		typed_command = h.raw("keys.chord", name="enter")
		pressed = h.raw("keys.press", key="enter")
		h.call("keys.chord", name="escape")
		check("never presses Enter in the Start menu, where typed text runs", not typed_command["ok"] and not pressed["ok"], typed_command.get("error"))
		time.sleep(0.4)
	finally:
		form.kill()

	dirty = Form("Yuna Unsaved", dirty=True)
	try:
		hwnd = dirty.hwnd(h)
		r = h.raw("windows.close", hwnd=hwnd)["result"]
		q = r.get("question") or {}
		check("reports the app's save question instead of claiming it closed", r["closed"] is False and "Save changes" in q.get("text", ""), q)
		no = next(b for b in q["buttons"] if b["name"] == "No")
		h.call("ui.act", ref=no["ref"], action="click")
		time.sleep(0.6)
		check("answers the save question", "close-prompt|No" in dirty.lines() and "closed" in dirty.lines())
	finally:
		dirty.kill()

	info = h.call("browsers.info")
	check("finds the default browser", bool(info["default"]), f"{info['default']} of {[b['id'] for b in info['installed']]}")
	check("lists saved sign-ins without passwords", set().union(*[set(a) for a in h.call("accounts.list")["accounts"]] or [set()]) <= {"site", "account", "saved"})

	if "--open" in sys.argv:
		file = pathlib.Path.home() / "Documents" / f"yuna-live-test-{int(time.time())}.txt"
		file.write_text("opened by a live test", encoding="utf-8")
		try:
			r = h.raw("open.path", path=str(file))
			out = r["result"]
			check("opens a file in front", out["visible"] and out["foreground"] and file.stem in out["window"]["title"], f"{r['ms']} ms {out.get('window')}")
			if file.stem in out.get("window", {}).get("title", ""):
				check("closes it again", h.call("windows.close", hwnd=out["window"]["hwnd"])["closed"])
		finally:
			file.unlink()
		r = h.raw("browsers.open", url="https://example.com/")
		out = r["result"]
		check("opens a page in the default browser, in front", out["foreground"] and "Example Domain" in h.call("foreground")["title"], f"{r['ms']} ms {out}")
		if "Example Domain" in h.call("foreground")["title"]:
			h.call("keys.chord", name="close_tab", hwnd=out["window"]["hwnd"])  # only the tab this test opened
finally:
	h.close()
print(f"\n{len(passed)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
