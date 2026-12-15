"""From a point in a picture of a window to a point on the screen, and nothing else.

A vision model answers in the picture's own terms (a box in thousandths of its width and height). Acting on that safely
needs the exact geometry the picture was taken with: the window's rectangle in physical pixels and the scale the picture
was reduced by (winhost's screen.grab). This module does that mapping and refuses whatever doesn't make sense: a box
outside the picture, a box covering most of the window ("the whole thing" is not a target), a point on the window's
border. It also compares two thumbprints of the same window to tell whether an action visibly changed anything.

Everything here is pure and synchronous, so the geometry is tested without Windows.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

BORDER_PX = 3  # never act on a window's outermost pixels: that is the resize frame, not content
MAX_TARGET_SHARE = 0.4  # a "target" covering 40% of the window is a guess about the whole window
THUMB_W, THUMB_H = 32, 18


@dataclass(frozen=True)
class Grab:
	"""One picture of one window, with where that window was when it was taken (all screen values are physical px)."""

	hwnd: int
	x: int
	y: int
	w: int
	h: int
	scale: float  # picture pixels per screen pixel (<= 1)
	width: int  # the picture's size
	height: int
	pid: int = 0
	process: str = ""
	title: str = ""
	dpi: int = 96
	foreground: bool = False
	covered: bool = False
	thumb: bytes = b""
	png: bytes = field(default=b"", repr=False)

	@classmethod
	def from_result(cls, result: dict) -> "Grab":
		rect = result["rect"]
		return cls(
			hwnd=int(result["hwnd"]), x=int(rect["x"]), y=int(rect["y"]), w=int(rect["w"]), h=int(rect["h"]),
			scale=float(result.get("scale") or 1.0), width=int(result.get("width") or rect["w"]), height=int(result.get("height") or rect["h"]),
			pid=int(result.get("pid") or 0), process=str(result.get("process") or ""), title=str(result.get("title") or ""),
			dpi=int(result.get("dpi") or 96), foreground=bool(result.get("foreground")), covered=bool(result.get("covered")),
			thumb=base64.b64decode(result.get("thumb") or ""), png=base64.b64decode(result.get("png_b64") or ""),
		)

	@property
	def windows_scaling(self) -> float:
		"""What Windows' display settings call "scale" for this window's monitor (1.25 at 125%)."""
		return self.dpi / 96

	def to_screen(self, px: float, py: float) -> tuple[int, int]:
		"""A picture pixel to the screen pixel it shows."""
		return round(self.x + px / self.scale), round(self.y + py / self.scale)

	def inside(self, sx: int, sy: int, margin: int = BORDER_PX) -> bool:
		return self.x + margin <= sx < self.x + self.w - margin and self.y + margin <= sy < self.y + self.h - margin

	def point_for_box(self, box_2d: list[float]) -> tuple[int, int] | None:
		"""The screen point at the centre of a model's box [ymin, xmin, ymax, xmax] in 0-1000, or None if the box isn't
		a believable target in this picture."""
		if len(box_2d) != 4:
			return None
		ymin, xmin, ymax, xmax = (float(v) for v in box_2d)
		if not (0 <= xmin < xmax <= 1000 and 0 <= ymin < ymax <= 1000):
			return None
		if (xmax - xmin) * (ymax - ymin) / 1_000_000 > MAX_TARGET_SHARE:
			return None
		px = (xmin + xmax) / 2000 * self.width
		py = (ymin + ymax) / 2000 * self.height
		sx, sy = self.to_screen(px, py)
		return (sx, sy) if self.inside(sx, sy) else None

	def screen_box(self, box_2d: list[float]) -> dict:
		"""The model's box as a screen rectangle (for the on-screen highlight)."""
		ymin, xmin, ymax, xmax = box_2d
		left, top = self.to_screen(xmin / 1000 * self.width, ymin / 1000 * self.height)
		right, bottom = self.to_screen(xmax / 1000 * self.width, ymax / 1000 * self.height)
		return {"x": left, "y": top, "width": max(1, right - left), "height": max(1, bottom - top)}

	def expect(self, require_foreground: bool = True) -> dict:
		"""The guard winhost checks before a pointer action: the same window, where and as it was."""
		return {"expect_hwnd": self.hwnd, "expect_rect": {"x": self.x, "y": self.y, "w": self.w, "h": self.h}, "require_foreground": require_foreground}

	def same_place(self, other: "Grab", tolerance: int = 4) -> bool:
		return self.hwnd == other.hwnd and max(abs(self.x - other.x), abs(self.y - other.y), abs(self.w - other.w), abs(self.h - other.h)) <= tolerance


def difference(before: bytes, after: bytes) -> float:
	"""How different two thumbprints are, 0 (identical) to 1. Different sizes (a resized window) count as changed."""
	if not before or not after or len(before) != len(after):
		return 1.0
	return sum(abs(a - b) for a, b in zip(before, after)) / (255 * len(before))


def changed_near(before: bytes, after: bytes, grab: Grab, sx: int, sy: int, radius: int = 2) -> float:
	"""The largest change in thumbprint cells around a screen point: a hover row lighting up, a button turning into a
	pause button. 0 when nothing near the point changed."""
	if not before or len(before) != len(after) or len(before) != THUMB_W * THUMB_H:
		return 1.0 if before != after else 0.0
	cx = min(THUMB_W - 1, max(0, int((sx - grab.x) / max(1, grab.w) * THUMB_W)))
	cy = min(THUMB_H - 1, max(0, int((sy - grab.y) / max(1, grab.h) * THUMB_H)))
	worst = 0
	for ty in range(max(0, cy - radius), min(THUMB_H, cy + radius + 1)):
		for tx in range(max(0, cx - radius), min(THUMB_W, cx + radius + 1)):
			i = ty * THUMB_W + tx
			worst = max(worst, abs(before[i] - after[i]))
	return worst / 255
