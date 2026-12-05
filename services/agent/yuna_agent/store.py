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
				self.set_profile_fact(key, label, value, source="fictional demo profile", review_status="approved")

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

	def approved_values(self) -> dict[str, str]:
		values = {key: fact["value"] for key, fact in self.profile().items() if fact["review_status"] == "approved"}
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

	def ai_config(self) -> dict:
		with self._lock:
			row = self._db.execute("SELECT value FROM app_settings WHERE key='ai_config'").fetchone()
		return json.loads(row[0]) if row else {}

	def set_ai_config(self, config: dict) -> None:
		with self._lock, self._db:
			self._db.execute("INSERT OR REPLACE INTO app_settings VALUES ('ai_config',?,?)", (json.dumps(config), now_ms()))

	def export_all(self) -> dict:
		return {"profile": self.profile(), "preferences": self.preferences(), "workflows": self.workflows(), "activity": self.activity(1000)}
