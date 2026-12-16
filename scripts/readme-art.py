"""Draws the README's banner and "at a glance" strip, in a dark and a light version, into docs/media.

    python scripts/readme-art.py

The pictures are SVG with their animation in CSS, so GitHub plays them inside <img> and they stay sharp at any size.
Colours are the home window's (apps/desktop/src/renderer/styles/home.css); the logo is embedded, because an SVG shown
as an image may not load anything else. Reduced motion stops every animation on a finished frame.
"""

from __future__ import annotations

import base64
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "media"

THEMES = {
	"dark": {"bg": "#0b0b0b", "bg2": "#141414", "ink": "#f5f3ee", "muted": "#a29f97", "faint": "#77746d", "line": "rgba(245,243,238,0.10)", "gold": "#d9c7a3", "gold2": "#f1e4c6", "glow": 0.20},
	"light": {"bg": "#f5f3ee", "bg2": "#ebe7de", "ink": "#141414", "muted": "#5c5952", "faint": "#75716a", "line": "rgba(20,20,20,0.10)", "gold": "#7a6136", "gold2": "#a8884f", "glow": 0.14},
}
SANS = "'Segoe UI Variable Display','Segoe UI',-apple-system,BlinkMacSystemFont,'Helvetica Neue',Arial,'Nirmala UI','Noto Sans Devanagari',sans-serif"
MONO = "'Cascadia Mono','SFMono-Regular',Menlo,Consolas,'Nirmala UI','Noto Sans Devanagari',monospace"

MARK = base64.b64encode((ROOT / "assets" / "brand" / "yuna-mark-128.png").read_bytes()).decode()


def banner(t: dict) -> str:
	w, h = 1280, 450
	rnd = random.Random(7)
	bars = []
	n, x0, x1, cy = 128, 96, 1184, 372
	step = (x1 - x0) / (n - 1)
	for i in range(n):
		d = (i - (n - 1) / 2) / ((n - 1) / 2)
		env = math.exp(-(d / 0.42) ** 2)
		bh = 4 + 58 * env * (0.45 + 0.55 * rnd.random())
		x = x0 + i * step
		speed = 1 + i % 5
		delay = -rnd.random() * 2
		bars.append(f'<rect class="b s{speed}" x="{x - 1.6:.1f}" y="{cy - bh / 2:.1f}" width="3.2" height="{bh:.1f}" rx="1.6" style="animation-delay:{delay:.2f}s"/>')
	return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="Yuna. Your computer. Just ask.">
<title>Yuna. Your computer. Just ask.</title>
<defs>
	<radialGradient id="glow" cx="50%" cy="100%" r="62%"><stop offset="0" stop-color="{t['gold']}" stop-opacity="{t['glow']}"/><stop offset="1" stop-color="{t['gold']}" stop-opacity="0"/></radialGradient>
	<radialGradient id="fade" cx="50%" cy="45%" r="60%"><stop offset="0" stop-color="#fff" stop-opacity="1"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
	<pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="11" cy="11" r="1" fill="{t['ink']}" fill-opacity="0.10"/></pattern>
	<mask id="dotmask"><rect width="{w}" height="{h}" fill="url(#fade)"/></mask>
	<linearGradient id="soft" x1="0" y1="0" x2="0" y2="1"><stop offset="0.15" stop-color="{t['gold2']}"/><stop offset="1" stop-color="{t['gold']}"/></linearGradient>
	<linearGradient id="wave" x1="{x0}" y1="0" x2="{x1}" y2="0" gradientUnits="userSpaceOnUse">
		<stop offset="0" stop-color="{t['gold']}" stop-opacity="0"/><stop offset="0.3" stop-color="{t['gold']}" stop-opacity="0.65"/>
		<stop offset="0.5" stop-color="{t['ink']}" stop-opacity="0.95"/><stop offset="0.7" stop-color="{t['gold']}" stop-opacity="0.65"/><stop offset="1" stop-color="{t['gold']}" stop-opacity="0"/>
	</linearGradient>
	<clipPath id="card"><rect width="{w}" height="{h}" rx="28"/></clipPath>
</defs>
<style>
	.b {{ fill: url(#wave); transform-box: fill-box; transform-origin: center; animation: talk 1.4s ease-in-out infinite alternate; }}
	.s1 {{ animation-duration: 0.9s; }} .s2 {{ animation-duration: 1.15s; }} .s3 {{ animation-duration: 1.4s; }} .s4 {{ animation-duration: 1.7s; }} .s5 {{ animation-duration: 2s; }}
	.ring {{ transform-box: fill-box; transform-origin: center; animation: ring 3.2s ease-out infinite; }}
	.glow {{ animation: breathe 6s ease-in-out infinite; }}
	@keyframes talk {{ from {{ transform: scaleY(0.25); }} to {{ transform: scaleY(1); }} }}
	@keyframes ring {{ 0% {{ transform: scale(1); opacity: 0.55; }} 70%, 100% {{ transform: scale(1.55); opacity: 0; }} }}
	@keyframes breathe {{ 50% {{ opacity: 0.6; }} }}
	@media (prefers-reduced-motion: reduce) {{ .b, .ring, .glow {{ animation: none; }} .ring {{ opacity: 0; }} }}
</style>
<g clip-path="url(#card)">
	<rect width="{w}" height="{h}" fill="{t['bg']}"/>
	<rect width="{w}" height="{h}" fill="url(#dots)" mask="url(#dotmask)"/>
	<rect class="glow" width="{w}" height="{h}" fill="url(#glow)"/>
	<circle class="ring" cx="640" cy="78" r="30" fill="none" stroke="{t['gold']}" stroke-width="1.5"/>
	<circle cx="640" cy="78" r="30" fill="{t['bg2']}" stroke="{t['line']}"/>
	<image x="614" y="52" width="52" height="52" xlink:href="data:image/png;base64,{MARK}" href="data:image/png;base64,{MARK}"/>
	<text x="640" y="152" text-anchor="middle" font-family="{MONO}" font-size="13" letter-spacing="3.2" fill="{t['gold']}">YUNA AI  ·  VOICE-FIRST FOR WINDOWS 11  ·  ENGLISH + नेपाली</text>
	<text x="640" y="236" text-anchor="middle" font-family="{SANS}" font-size="74" font-weight="650" letter-spacing="-2.6" fill="{t['ink']}">Your computer. <tspan fill="url(#soft)">Just ask.</tspan></text>
	<text x="640" y="288" text-anchor="middle" font-family="{SANS}" font-size="20" fill="{t['muted']}">Hears what you want, does it on your computer, and shows you every step.</text>
	{''.join(bars)}
	<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="27.5" fill="none" stroke="{t['line']}"/>
</g>
</svg>
"""


GLANCE = [
	("Ctrl + Space", "brings her up from any app"),
	("Local only", "by default: nothing goes to Google"),
	("EN · नेपाली", "or both in one sentence"),
	("1,260+ tests", "agent and desktop, all passing"),
]


def glance(t: dict) -> str:
	w, h = 1280, 136
	cells = []
	cw = w / len(GLANCE)
	for i, (value, label) in enumerate(GLANCE):
		cx = cw * i + cw / 2
		if i:
			cells.append(f'<line x1="{cw * i:.0f}" y1="34" x2="{cw * i:.0f}" y2="{h - 34}" stroke="{t["line"]}"/>')
		cells.append(f'<text x="{cx:.0f}" y="66" text-anchor="middle" font-family="{SANS}" font-size="30" font-weight="620" letter-spacing="-0.8" fill="{t["ink"]}">{value}</text>')
		cells.append(f'<text x="{cx:.0f}" y="96" text-anchor="middle" font-family="{SANS}" font-size="15" fill="{t["muted"]}">{label}</text>')
	return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="At a glance: {'; '.join(f'{v}, {l}' for v, l in GLANCE)}">
<title>At a glance</title>
<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="22" fill="{t['bg2']}" stroke="{t['line']}"/>
<rect x="{w / 2 - 60}" y="0.5" width="120" height="1.5" fill="{t['gold']}" opacity="0.8"/>
{''.join(cells)}
</svg>
"""


def main() -> None:
	for name, t in THEMES.items():
		(OUT / f"banner-{name}.svg").write_text(banner(t), encoding="utf-8", newline="\n")
		(OUT / f"glance-{name}.svg").write_text(glance(t), encoding="utf-8", newline="\n")
	print("wrote banner-*.svg and glance-*.svg in", OUT)


if __name__ == "__main__":
	main()
