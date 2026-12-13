"""Fictional demo sites for Yuna: a multi-step college application, a differently built volunteer form, a test shop, and
small stand-ins for a social network, a video site with a short-video feed, and an upload form.

Standard library only. Submissions are kept in memory; /api/_verifier/* exists for the test verifier and is never
called by the agent (it works only through the browser, like a person would).
"""

from __future__ import annotations

import json
import mimetypes
import random
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITES = Path(__file__).parent / "sites"
LOCK = threading.Lock()
SUBMISSIONS: dict[str, list[dict]] = {"college": [], "volunteer": [], "shop": [], "posts": []}
BY_TOKEN: dict[str, dict] = {}

PRODUCTS = [
	{"id": "p1", "name": "Pebble Lite 13", "battery_hours": 11, "price": 649.0, "seller": "Pebble Supply"},
	{"id": "p2", "name": "Pebble Air 14", "battery_hours": 17, "price": 799.0, "seller": "Pebble Supply"},
	{"id": "p3", "name": "Pebble Pro 15", "battery_hours": 14, "price": 1099.0, "seller": "Pebble Supply"},
]
SHIPPING = {"standard": 0.0, "express": 24.0}

REQUIRED = {
	"college": ["first_name", "last_name", "email", "phone", "dob", "country", "school", "grad_year", "gpa", "major", "intake", "level", "declaration"],
	"volunteer": ["given_name", "family_name", "email", "mobile", "dob", "shift", "emergency_phone", "code_of_conduct"],
	"shop": ["full_name", "email", "address", "shipping", "items"],
}
PREFIX = {"college": "HC", "volunteer": "RV", "shop": "PS"}


def reference(kind: str) -> str:
	return f"{PREFIX[kind]}-{time.strftime('%Y')}-{random.randint(10000, 99999)}"


class Handler(BaseHTTPRequestHandler):
	server_version = "YunaFixtures/1"

	def log_message(self, *args) -> None:  # quiet
		pass

	def _json(self, status: int, body: object) -> None:
		data = json.dumps(body).encode()
		self.send_response(status)
		self.send_header("content-type", "application/json")
		self.send_header("content-length", str(len(data)))
		self.send_header("cache-control", "no-store")
		self.end_headers()
		self.wfile.write(data)

	def do_GET(self) -> None:
		path = self.path.split("?", 1)[0]
		if path == "/health":
			return self._json(200, {"ok": True})
		if path == "/api/shop/products":
			return self._json(200, PRODUCTS)
		if path.startswith("/api/_verifier/"):
			kind = path.rsplit("/", 1)[1]
			with LOCK:
				return self._json(200, SUBMISSIONS.get(kind, []))
		routes = {
			"/": "index.html",
			"/college/apply": "college/apply.html",
			"/volunteer/signup": "volunteer/signup.html",
			"/shop": "shop/index.html",
			"/shop/": "shop/index.html",
			"/shop/checkout": "shop/checkout.html",
			"/social/login": "social/login.html",
			"/social/feed": "social/feed.html",
			"/videos": "videos/index.html",
			"/videos/watch": "videos/watch.html",
			"/videos/shorts": "videos/shorts.html",
			"/upload": "upload.html",
		}
		relative = routes.get(path, path.lstrip("/"))
		file = (SITES / relative).resolve()
		if not str(file).startswith(str(SITES.resolve())) or not file.is_file():
			self.send_error(HTTPStatus.NOT_FOUND)
			return
		data = file.read_bytes()
		self.send_response(200)
		self.send_header("content-type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
		self.send_header("content-length", str(len(data)))
		self.send_header("cache-control", "no-store")
		self.end_headers()
		self.wfile.write(data)

	def do_POST(self) -> None:
		path = self.path.split("?", 1)[0]
		if path == "/api/social/posts":  # a test post: kept in memory so a test can count that it arrived exactly once
			length = int(self.headers.get("content-length") or 0)
			try:
				text = str(json.loads(self.rfile.read(min(length, 20_000)) or b"{}").get("text", "")).strip()
			except (json.JSONDecodeError, AttributeError):
				return self._json(400, {"error": "bad json"})
			if not text:
				return self._json(422, {"error": "empty"})
			with LOCK:
				SUBMISSIONS["posts"].append({"text": text[:3000]})
			return self._json(200, {"ok": True})
		kind = {"/api/college/applications": "college", "/api/volunteer/signups": "volunteer", "/api/shop/orders": "shop"}.get(path)
		if kind is None:
			self.send_error(HTTPStatus.NOT_FOUND)
			return
		length = int(self.headers.get("content-length") or 0)
		try:
			body = json.loads(self.rfile.read(min(length, 200_000)) or b"{}")
		except json.JSONDecodeError:
			return self._json(400, {"error": "bad json"})
		missing = [key for key in REQUIRED[kind] if not body.get(key)]
		if missing:
			return self._json(422, {"error": "missing", "fields": missing})
		token = str(body.get("submission_token", ""))
		time.sleep(0.6)  # a little server latency, like a real site
		with LOCK:
			if token and token in BY_TOKEN:  # idempotent: the same page submitting twice gets the same receipt
				return self._json(200, BY_TOKEN[token])
			if kind == "shop":
				items = [p for p in PRODUCTS if p["id"] in body["items"]]
				subtotal = sum(p["price"] for p in items)
				body["total"] = round(subtotal + SHIPPING.get(body["shipping"], 0.0), 2)
				body["test_order"] = True
			receipt = {"reference": reference(kind), "received_at": time.strftime("%Y-%m-%d %H:%M:%S")}
			SUBMISSIONS[kind].append({**body, **receipt})
			if token:
				BY_TOKEN[token] = receipt
		return self._json(200, receipt)


if __name__ == "__main__":
	ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
