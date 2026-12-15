"""The credential broker against the fictional Ripple sign-in page, in the owner's own browser. Uses a made-up account in
Windows Credential Manager and removes it afterwards."""
import subprocess, sys, time
from host import Host

ACCOUNT, SECRET = "fixture@example.com", "not-a-real-password-7431"
h, failed = Host(), 0


def check(name, ok, detail=""):
	global failed
	failed += not ok
	print(("ok   " if ok else "FAIL ") + name, detail)


def vault(*args):
	subprocess.run(["cmdkey", *args], capture_output=True, check=False)


transcript = []
raw = h.raw
h.raw = lambda *a, **k: (transcript.append(reply := raw(*a, **k)), reply)[1]
vault(f"/generic:Yuna:localhost:{ACCOUNT}", f"/user:{ACCOUNT}", f"/pass:{SECRET}")
vault(f"/generic:Yuna:ripple.example:{ACCOUNT}", f"/user:{ACCOUNT}", f"/pass:{SECRET}")
w = 0
try:
	w = h.call("browsers.open", url="http://localhost:8088/social/login.html")["window"]["hwnd"]
	accounts = h.call("accounts.list", site="localhost")["accounts"]
	check("lists the saved account by name only", [a["account"] for a in accounts] == [ACCOUNT] and set(accounts[0]) == {"site", "account", "saved"}, accounts)
	items = [e for e in h.call("ui.snapshot", hwnd=w)["elements"] if e.get("page")]
	email = next(e for e in items if e["name"] == "Email" and e["role"] == "edit")
	box = next(e for e in items if e.get("password"))
	check("set refuses a password box", not h.raw("ui.act", ref=box["ref"], action="set", value="x")["ok"])
	wrong = h.raw("accounts.fill", ref=box["ref"], site="ripple.example", account=ACCOUNT)
	check("a sign-in for another site is refused", not wrong["ok"], wrong.get("error"))
	wrong = h.raw("accounts.fill", ref=email["ref"], site="localhost", account=ACCOUNT)
	check("never written into an ordinary box", not wrong["ok"], wrong.get("error"))
	check("fills the account name", h.call("ui.act", ref=email["ref"], action="set", value=ACCOUNT)["verified"])
	filled = h.raw("accounts.fill", ref=box["ref"], site="localhost", account=ACCOUNT)
	check("fills the password", filled["ok"], f"{filled['ms']} ms {filled.get('error') or filled['result']}")
	button = next(e for e in h.call("ui.snapshot", hwnd=w)["elements"] if e.get("page") and e["role"] == "button" and e["name"] == "Sign in")
	h.call("ui.act", ref=button["ref"], action="click")
	time.sleep(1)
	url = h.call("ui.snapshot", hwnd=w).get("url", "")
	check("the page accepted it and signed in", "/social/feed" in url, url)
	# A hostile page: a faked inner document claiming another site, and a "show password" button.
	h.call("browsers.open", url="http://localhost:8088/social/spoof.html")
	time.sleep(0.8)
	items = [e for e in h.call("ui.snapshot", hwnd=w)["elements"] if e.get("page")]
	box = next(e for e in items if e.get("password"))
	spoofed = h.raw("accounts.fill", ref=box["ref"], site="ripple.example", account=ACCOUNT)
	check("a faked inner page doesn't get another site's password", not spoofed["ok"], spoofed.get("error"))
	real = h.raw("accounts.fill", ref=box["ref"], site="localhost", account=ACCOUNT)
	print("     the page's own site, with a faked document inside:", "filled" if real["ok"] else real["error"])
	show = next(e for e in items if e["name"] == "Show password")
	h.call("ui.act", ref=show["ref"], action="click")
	time.sleep(0.4)
	shown = [e for e in h.call("ui.snapshot", hwnd=w)["elements"] if e.get("page") and e["role"] == "edit"]
	check("a revealed password box still reads as secret", any(e.get("password") for e in shown), [e.get("value") for e in shown])
	h.raw("ui.act", ref=next(e for e in shown if e.get("password"))["ref"], action="read")
	h.call("keys.chord", name="close_tab", hwnd=w)
	time.sleep(0.4)
	check("the password never came back in any reply", SECRET not in repr(transcript) and SECRET not in repr(h.events))
finally:
	check("forgets the sign-in", h.raw("accounts.forget", site="localhost", account=ACCOUNT)["ok"])
	vault(f"/delete:Yuna:ripple.example:{ACCOUNT}")
	if w and h.call("ui.snapshot", hwnd=w).get("url", "").startswith("http://localhost:8088/"):
		h.call("keys.chord", name="close_tab", hwnd=w)
	check("nothing of the test is left in the vault", not h.call("accounts.list")["accounts"] or all(a["account"] != ACCOUNT for a in h.call("accounts.list")["accounts"]))
	h.close()
print("failed:", failed)
