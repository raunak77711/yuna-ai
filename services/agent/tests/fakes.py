"""A scripted stand-in for BrowserSession: a small multi-step form with real state, so controller logic can be tested
deterministically. It records every mutation so tests can assert exactly what was (and wasn't) executed."""

from __future__ import annotations

import asyncio

from yuna_agent.contracts import FieldKind, FieldOption, ObservedButton, ObservedField, PageMetrics, PageObservation, Rect


def text(field_id: str, label: str, required: bool = True) -> dict:
	return {"field_id": field_id, "label": label, "kind": FieldKind.text, "required": required, "options": [], "value": ""}


def select(field_id: str, label: str, options: list[str], required: bool = True) -> dict:
	return {
		"field_id": field_id,
		"label": label,
		"kind": FieldKind.select,
		"required": required,
		"options": [FieldOption(value=o, label=o) for o in options],
		"value": "",
	}


def checkbox(field_id: str, label: str) -> dict:
	return {"field_id": field_id, "label": label, "kind": FieldKind.checkbox, "required": True, "options": [], "value": "", "checked": False}


class FakeBrowser:
	def __init__(self, steps: list[list[dict]], url: str = "http://localhost:8088/apply") -> None:
		self.steps = steps
		self.step = 0
		self.url = url
		self.receipt = ""
		self.mutations: list[tuple] = []
		self.execution_lock = asyncio.Lock()
		self.submit_behaviour = "receipt"  # or "timeout" (outcome unknown) or "silent"
		self.refuse_values: set[str] = set()  # field ids that silently ignore input (stale/changed selector)
		self.page_text_injection = ""
		self.visible = True  # False: window minimised / another tab in front (Chrome renders nothing)

	def _field(self, element_id: str) -> dict | None:
		for page in self.steps:
			for field in page:
				if field["field_id"] == element_id:
					return field
		return None

	async def page_targets(self):
		return [{"targetId": "t1", "url": self.url, "title": "Demo form"}]

	async def focused_target(self):
		return (await self.page_targets())[0]

	async def observe(self, target_id: str) -> PageObservation:
		if self.receipt:
			return PageObservation(target_id=target_id, url=self.url, title="Done", page_revision=1, heading="Received",
				receipt_reference=self.receipt, receipt_text=f"Reference: {self.receipt}")
		page = self.steps[self.step]
		fields = [ObservedField(**{k: v for k, v in field.items()}) for field in page]
		buttons = []
		if self.step > 0:
			buttons.append(ObservedButton(button_id="back", text="Back", kind="back"))
		if self.step < len(self.steps) - 1:
			buttons.append(ObservedButton(button_id="next", text="Next", kind="next"))
		else:
			buttons.append(ObservedButton(button_id="submit", text="Submit", kind="submit"))
		review = " | ".join(f"{f['label']}={f['value']}" for p in self.steps for f in p) + self.page_text_injection
		return PageObservation(target_id=target_id, url=self.url, title="Demo form", page_revision=1,
			heading=f"Step {self.step + 1}", fields=fields, buttons=buttons, review_text=review)

	async def bounds(self, target_id, element_id):
		return Rect(x=10, y=10, width=100, height=20)

	async def metrics(self, target_id):
		return PageMetrics(screen_x=0, screen_y=0, outer_width=1000, outer_height=800, inner_width=1000, inner_height=700, device_pixel_ratio=1)

	async def find(self, target_id, query):
		return None

	async def read_value(self, target_id, element_id):
		field = self._field(element_id)
		if field is None:
			raise RuntimeError("gone")
		if field["kind"] == FieldKind.checkbox:
			return "checked" if field.get("checked") else ""
		return field["value"]

	async def fill_text(self, target_id, element_id, value):
		self.mutations.append(("fill", element_id, value))
		if element_id not in self.refuse_values:
			self._field(element_id)["value"] = value

	async def set_value(self, target_id, element_id, value):
		await self.fill_text(target_id, element_id, value)

	async def select_option(self, target_id, element_id, value):
		self.mutations.append(("select", element_id, value))
		field = self._field(element_id)
		field["value"] = next(o.label for o in field["options"] if o.value == value)

	async def set_checked(self, target_id, element_id, checked):
		self.mutations.append(("check", element_id))
		self._field(element_id)["checked"] = True

	async def is_visible(self, target_id):
		return self.visible

	async def click(self, target_id, element_id):
		assert self.visible, "a trusted click was sent to a hidden page (in real Chrome it would hang)"
		self.mutations.append(("click", element_id))
		if element_id == "next":
			self.step += 1
		elif element_id == "back":
			self.step -= 1
		elif element_id == "submit":
			if self.submit_behaviour == "timeout":
				self.receipt = "HC-2026-11111"  # the server got it, but the client never heard back
				raise asyncio.TimeoutError()
			if self.submit_behaviour == "receipt":
				self.receipt = "HC-2026-12345"

	async def wait_for_change(self, target_id, previous_url, previous_heading, timeout=10):
		await asyncio.sleep(0)
		if self.submit_behaviour == "silent" and not self.receipt and previous_heading.startswith("Step"):
			return None
		return await self.observe(target_id)

	async def open_url(self, url):
		return "t1"

	async def close(self):
		pass
