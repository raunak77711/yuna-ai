"""Local store: approved profile facts, reusable workflows and diagnostic activity.

Profile values are encrypted with AES-GCM using YUNA_DATA_KEY, which lives in the environment (.env on the host), never
in the database. Workflows and activity hold labels, structure and outcomes only, never profile values.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import threading
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .contracts import new_id, now_ms

DEMO_SOURCE = "fictional demo profile"
# Fictional demo profile. Every value is invented for the demo and marked as such.
DEMO_PROFILE: list[tuple[str, str, str]] = [
	("first_name", "First name", "Mira"),
	("last_name", "Last name", "Okafor"),
	("email", "Email", "mira.okafor@example.edu"),
	("phone", "Phone", "+1 555 0142"),
	("date_of_birth", "Date of birth", "2007-03-14"),
	("address_line", "Street address", "48 Linden Row"),
	("city", "City", "Brookfield"),
	("postal_code", "Postal code", "40215"),
	("country", "Country of residence", "United States"),
	("nationality", "Nationality", "Nigerian"),
	("high_school", "High school", "Brookfield Central High School"),
	("graduation_year", "Graduation year", "2026"),
	("gpa", "GPA", "3.8"),
	("english_test", "English proficiency test", "Duolingo English Test"),
	("intake_preference", "Preferred intake", "Fall 2027"),
	("program_level", "Program level", "Undergraduate"),
]


class Store:
	def __init__(self, data_dir: str, key_b64: str) -> None:
		Path(data_dir).mkdir(parents=True, exist_ok=True)
		self._lock = threading.Lock()
		self._db = sqlite3.connect(os.path.join(data_dir, "yuna.db"), check_same_thread=False)
		self._db.execute("PRAGMA journal_mode=WAL")
		self._db.executescript(
			"""
			CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, label TEXT, value BLOB, source TEXT,
				updated_at INTEGER, review_status TEXT);
			CREATE TABLE IF NOT EXISTS workflows (workflow_id TEXT PRIMARY KEY, name TEXT, body TEXT, created_at INTEGER,
				last_success INTEGER, success_count INTEGER DEFAULT 0);
			CREATE TABLE IF NOT EXISTS activity (activity_id TEXT PRIMARY KEY, task_id TEXT, kind TEXT, status TEXT,
				summary TEXT, evidence TEXT, at INTEGER);
			CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value BLOB, source TEXT, updated_at INTEGER);
			CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);
			CREATE TABLE IF NOT EXISTS reading_positions (doc_id TEXT PRIMARY KEY, title TEXT, source TEXT, location TEXT,
				chapter INTEGER, paragraph INTEGER, finished INTEGER DEFAULT 0, updated_at INTEGER);
			CREATE TABLE IF NOT EXISTS reminders (reminder_id TEXT PRIMARY KEY, text TEXT, due_at INTEGER, recurrence TEXT,
				timezone TEXT, status TEXT, created_at INTEGER, last_fired_at INTEGER);
			CREATE TABLE IF NOT EXISTS audit (audit_id TEXT PRIMARY KEY, at INTEGER, tool TEXT, permission TEXT, summary TEXT,
				outcome TEXT, detail TEXT);
			CREATE TABLE IF NOT EXISTS site_permissions (host TEXT PRIMARY KEY, capabilities TEXT, updated_at INTEGER);
			"""
		)
		self._aes = AESGCM(base64.urlsafe_b64decode(key_b64)) if key_b64 else None

	# ---- encryption ----

	def _seal(self, value: str) -> bytes:
		if self._aes is None:
			raise RuntimeError("YUNA_DATA_KEY is not set; refusing to store profile values unencrypted")
		nonce = os.urandom(12)
		return nonce + self._aes.encrypt(nonce, value.encode(), None)

	def _open(self, blob: bytes) -> str:
		if self._aes is None:
			raise RuntimeError("YUNA_DATA_KEY is not set")
		return self._aes.decrypt(blob[:12], blob[12:], None).decode()

	# ---- profile ----

	def seed_demo_profile_if_empty(self) -> None:
		with self._lock:
			count = self._db.execute("SELECT COUNT(*) FROM profile").fetchone()[0]
		if count == 0 and self._aes is not None:
			for key, label, value in DEMO_PROFILE:
				self.set_profile_fact(key, label, value, source=DEMO_SOURCE, review_status="approved")

	def set_profile_fact(self, key: str, label: str, value: str, source: str, review_status: str = "approved") -> None:
		with self._lock, self._db:
			self._db.execute(
				"INSERT OR REPLACE INTO profile VALUES (?,?,?,?,?,?)",
				(key, label, self._seal(value), source, now_ms(), review_status),
			)

	def delete_profile_fact(self, key: str) -> None:
		with self._lock, self._db:
			self._db.execute("DELETE FROM profile WHERE key=?", (key,))

	def profile(self, include_values: bool = True) -> dict[str, dict]:
		with self._lock:
			rows = self._db.execute("SELECT key,label,value,source,updated_at,review_status FROM profile").fetchall()
		facts = {}
		for key, label, blob, source, updated_at, review_status in rows:
			fact = {"key": key, "label": label, "source": source, "updated_at": updated_at, "review_status": review_status}
			if include_values:
				fact["value"] = self._open(blob)
			facts[key] = fact
		return facts

	def approved_values(self, demo: bool = True) -> dict[str, str]:
		"""What Yuna may type into forms. Without `demo`, only the owner's own facts, not the fictional person's."""
		values = {key: fact["value"] for key, fact in self.profile().items() if fact["review_status"] == "approved" and (demo or fact["source"] != DEMO_SOURCE)}
		if "full_name" not in values and values.get("first_name") and values.get("last_name"):
			values["full_name"] = f"{values['first_name']} {values['last_name']}"  # derived, not a new fact
		return values

	# ---- workflows ----

	def save_workflow(self, name: str, body: dict) -> str:
		workflow_id = new_id("wf")
		with self._lock, self._db:
			self._db.execute(
				"INSERT INTO workflows VALUES (?,?,?,?,?,1)", (workflow_id, name, json.dumps(body), now_ms(), now_ms())
			)
		return workflow_id

	def workflows(self) -> list[dict]:
		with self._lock:
			rows = self._db.execute(
				"SELECT workflow_id,name,body,created_at,last_success,success_count FROM workflows ORDER BY last_success DESC"
			).fetchall()
		return [
			{"workflow_id": r[0], "name": r[1], "body": json.loads(r[2]), "created_at": r[3], "last_success": r[4], "success_count": r[5]}
			for r in rows
		]

	def mark_workflow_success(self, workflow_id: str) -> None:
		with self._lock, self._db:
			self._db.execute(
				"UPDATE workflows SET last_success=?, success_count=success_count+1 WHERE workflow_id=?", (now_ms(), workflow_id)
			)

	def rename_workflow(self, workflow_id: str, name: str) -> bool:
		with self._lock, self._db:
			row = self._db.execute("SELECT body FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
			if row is None:
				return False
			self._db.execute("UPDATE workflows SET name=?, body=? WHERE workflow_id=?", (name, json.dumps({**json.loads(row[0]), "name": name}), workflow_id))
		return True

	def delete_workflow(self, workflow_id: str) -> None:
		with self._lock, self._db:
			self._db.execute("DELETE FROM workflows WHERE workflow_id=?", (workflow_id,))

	# ---- activity ----

	def record_activity(self, task_id: str, kind: str, status: str, summary: str, evidence: list[str]) -> None:
		with self._lock, self._db:
			self._db.execute(
				"INSERT INTO activity VALUES (?,?,?,?,?,?,?)",
				(new_id("act"), task_id, kind, status, summary, json.dumps(evidence), now_ms()),
			)

	def activity(self, limit: int = 30) -> list[dict]:
		with self._lock:
			rows = self._db.execute(
				"SELECT task_id,kind,status,summary,evidence,at FROM activity ORDER BY at DESC LIMIT ?", (limit,)
			).fetchall()
		return [{"task_id": r[0], "kind": r[1], "status": r[2], "summary": r[3], "evidence": json.loads(r[4]), "at": r[5]} for r in rows]

	def clear_activity(self) -> None:
		with self._lock, self._db:
			self._db.execute("DELETE FROM activity")

	# ---- preferences (opt-in memory: only what the user asked Yuna to remember; listed and deletable in Settings) ----

	PREFERENCE_KEYS = {"language", "music_service", "favourite_song", "favourite_artist", "vocabulary", "name", "apps"}

	def set_preference(self, key: str, value: str, source: str = "you asked me to remember") -> None:
		if key not in self.PREFERENCE_KEYS:
			raise ValueError(f"unknown preference {key}")
		with self._lock, self._db:
			self._db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?,?,?)", (key, self._seal(value[:500]), source, now_ms()))

	def preferences(self) -> dict[str, dict]:
		with self._lock:
			rows = self._db.execute("SELECT key,value,source,updated_at FROM preferences").fetchall()
		return {key: {"key": key, "value": self._open(blob), "source": source, "updated_at": at} for key, blob, source, at in rows}

	def delete_preference(self, key: str) -> None:
		with self._lock, self._db:
			self._db.execute("DELETE FROM preferences WHERE key=?", (key,))

	# ---- app settings (Yuna's own configuration, e.g. which AI provider handles which job; not personal memory) ----

	def setting(self, key: str, private: bool = False):
		"""One of Yuna's own settings. `private` ones (account names) are encrypted like the profile."""
		with self._lock:
			row = self._db.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
		if not row:
			return None
		return json.loads(self._open(base64.b64decode(row[0])) if private else row[0])

	def set_setting(self, key: str, value, private: bool = False) -> None:
		text = json.dumps(value)
		with self._lock, self._db:
			self._db.execute("INSERT OR REPLACE INTO app_settings VALUES (?,?,?)", (key, base64.b64encode(self._seal(text)).decode() if private else text, now_ms()))

	def ai_config(self) -> dict:
		with self._lock:
			row = self._db.execute("SELECT value FROM app_settings WHERE key='ai_config'").fetchone()
		return json.loads(row[0]) if row else {}

	def set_ai_config(self, config: dict) -> None:
		with self._lock, self._db:
			self._db.execute("INSERT OR REPLACE INTO app_settings VALUES ('ai_config',?,?)", (json.dumps(config), now_ms()))

	# ---- website permissions (which sites Yuna may act on; asked once, listed and revocable in Settings) ----

	def site_capabilities(self, host: str) -> list[str]:
		with self._lock:
			row = self._db.execute("SELECT capabilities FROM site_permissions WHERE host=?", (host,)).fetchone()
		return json.loads(row[0]) if row else []

	def set_site_capabilities(self, host: str, capabilities: list[str]) -> None:
		with self._lock, self._db:
			self._db.execute("INSERT OR REPLACE INTO site_permissions VALUES (?,?,?)", (host[:253], json.dumps(capabilities), now_ms()))

	def delete_site(self, host: str) -> bool:
		with self._lock, self._db:
			return self._db.execute("DELETE FROM site_permissions WHERE host=?", (host,)).rowcount > 0

	def sites(self) -> list[dict]:
		with self._lock:
			rows = self._db.execute("SELECT host, capabilities, updated_at FROM site_permissions ORDER BY host").fetchall()
		return [{"host": host, "capabilities": json.loads(capabilities), "updated_at": at} for host, capabilities, at in rows]

	# ---- reading positions (where each article or book was left; titles and positions only, never the text) ----

	def save_reading(self, doc_id: str, title: str, source: str, location: str, chapter: int, paragraph: int, finished: bool = False) -> None:
		with self._lock, self._db:
			self._db.execute(
				"INSERT OR REPLACE INTO reading_positions VALUES (?,?,?,?,?,?,?,?)",
				(doc_id, title[:300], source, location[:2000], int(chapter), int(paragraph), int(finished), now_ms()),
			)

	def reading(self, doc_id: str) -> dict | None:
		with self._lock:
			row = self._db.execute("SELECT * FROM reading_positions WHERE doc_id=?", (doc_id,)).fetchone()
		return self._reading_row(row) if row else None

	def last_reading(self, unfinished_only: bool = True) -> dict | None:
		with self._lock:
			row = self._db.execute(
				"SELECT * FROM reading_positions" + (" WHERE finished=0" if unfinished_only else "") + " ORDER BY updated_at DESC LIMIT 1"
			).fetchone()
		return self._reading_row(row) if row else None

	def readings(self, limit: int = 50) -> list[dict]:
		with self._lock:
			rows = self._db.execute("SELECT * FROM reading_positions ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
		return [self._reading_row(row) for row in rows]

	def delete_reading(self, doc_id: str) -> bool:
		with self._lock, self._db:
			return self._db.execute("DELETE FROM reading_positions WHERE doc_id=?", (doc_id,)).rowcount > 0

	@staticmethod
	def _reading_row(row) -> dict:
		keys = ("doc_id", "title", "source", "location", "chapter", "paragraph", "finished", "updated_at")
		item = dict(zip(keys, row))
		item["finished"] = bool(item["finished"])
		return item

	# ---- reminders (local; delivered by the agent's scheduler) ----

	_REMINDER_KEYS = ("reminder_id", "text", "due_at", "recurrence", "timezone", "status", "created_at", "last_fired_at")

	def add_reminder(self, text: str, due_at: int, recurrence: str, timezone: str) -> dict:
		reminder_id = new_id("rem")
		with self._lock, self._db:
			self._db.execute("INSERT INTO reminders VALUES (?,?,?,?,?,?,?,?)", (reminder_id, self._seal(text[:500]), int(due_at), recurrence, timezone, "scheduled", now_ms(), None))
		saved = self.reminder(reminder_id)
		if saved is None:  # read back: a reminder is only "set" once it's really in the database
			raise RuntimeError("the reminder was not saved")
		return saved

	def reminder(self, reminder_id: str) -> dict | None:
		with self._lock:
			row = self._db.execute("SELECT * FROM reminders WHERE reminder_id=?", (reminder_id,)).fetchone()
		return self._reminder_row(row) if row else None

	def _reminder_row(self, row) -> dict:
		reminder = dict(zip(self._REMINDER_KEYS, row))
		reminder["text"] = self._open(reminder["text"])  # sealed at rest like other personal data
		return reminder

	def reminders(self, include_done: bool = False) -> list[dict]:
		query = "SELECT * FROM reminders" + ("" if include_done else " WHERE status='scheduled'") + " ORDER BY due_at"
		with self._lock:
			rows = self._db.execute(query).fetchall()
		return [self._reminder_row(row) for row in rows]

	def due_reminders(self, now: int) -> list[dict]:
		with self._lock:
			rows = self._db.execute("SELECT * FROM reminders WHERE status='scheduled' AND due_at<=? ORDER BY due_at", (now,)).fetchall()
		return [self._reminder_row(row) for row in rows]

	def update_reminder(self, reminder_id: str, **fields) -> dict | None:
		allowed = {k: v for k, v in fields.items() if k in ("text", "due_at", "recurrence", "status", "last_fired_at", "timezone")}
		if "text" in allowed:
			allowed["text"] = self._seal(str(allowed["text"])[:500])
		if allowed:
			with self._lock, self._db:
				self._db.execute(f"UPDATE reminders SET {', '.join(f'{k}=?' for k in allowed)} WHERE reminder_id=?", (*allowed.values(), reminder_id))
		return self.reminder(reminder_id)

	def delete_reminder(self, reminder_id: str) -> bool:
		with self._lock, self._db:
			return self._db.execute("DELETE FROM reminders WHERE reminder_id=?", (reminder_id,)).rowcount > 0

	# ---- audit (every tool Yuna runs: what, at which permission level, and the outcome; no personal values) ----

	def record_audit(self, tool: str, permission: str, summary: str, outcome: str, detail: str = "") -> None:
		with self._lock, self._db:
			self._db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?,?)", (new_id("aud"), now_ms(), tool, permission, summary[:300], outcome, detail[:300]))
			self._db.execute("DELETE FROM audit WHERE audit_id NOT IN (SELECT audit_id FROM audit ORDER BY at DESC LIMIT 5000)")

	def audit(self, limit: int = 200) -> list[dict]:
		with self._lock:
			rows = self._db.execute("SELECT audit_id, at, tool, permission, summary, outcome, detail FROM audit ORDER BY at DESC LIMIT ?", (limit,)).fetchall()
		return [dict(zip(("audit_id", "at", "tool", "permission", "summary", "outcome", "detail"), row)) for row in rows]

	def export_all(self) -> dict:
		return {
			"profile": self.profile(),
			"preferences": self.preferences(),
			"workflows": self.workflows(),
			"activity": self.activity(1000),
			"reminders": self.reminders(include_done=True),
			"reading": self.readings(500),
			"audit": self.audit(1000),
			"sites": self.sites(),
		}
