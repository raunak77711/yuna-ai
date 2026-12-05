// Yuna's signature visual: a horizon of fine lines of light around her face. The lines move only with real sound
// (the microphone while she listens, her own voice while she speaks), using the levels the floating assistant
// measures. Thinking and working are shown as light travelling along the horizon, never as fake audio. Resting is a
// slow, even breath of brightness. Drawn on one canvas, paused when off screen or when the window is hidden.
import { useEffect, useRef } from 'react';
import type { Phase } from './store';

interface Props {
	phase: Phase;
	levels: React.MutableRefObject<number[]>;
	reduced: boolean;
	theme: 'dark' | 'light';
	/** Illustrative mode for the product demo: levels come from the caller, and the canvas says so via its label. */
	label?: string;
	compact?: boolean;
}

const LINES = 132;

export function VoiceField({ phase, levels, reduced, theme, label, compact = false }: Props) {
	const canvas = useRef<HTMLCanvasElement>(null);
	const ring = useRef<HTMLSpanElement>(null);
	const phaseRef = useRef(phase);
	phaseRef.current = phase;

	useEffect(() => {
		const element = canvas.current;
		if (!element) return;
		const context = element.getContext('2d');
		if (!context) return;
		const heights = new Float32Array(LINES);
		let visible = true;
		let frame = 0;
		let width = 0;
		let height = 0;
		let started = performance.now();
		let energy = 0;

		const resize = () => {
			const ratio = Math.min(2.5, window.devicePixelRatio || 1);
			const rect = element.getBoundingClientRect();
			width = rect.width;
			height = rect.height;
			element.width = Math.round(width * ratio);
			element.height = Math.round(height * ratio);
			context.setTransform(ratio, 0, 0, ratio, 0, 0);
		};
		resize();
		const observer = new ResizeObserver(resize);
		observer.observe(element);
		const seen = new IntersectionObserver(([entry]) => {
			visible = entry.isIntersecting;
			if (visible && !frame) frame = requestAnimationFrame(draw);
		});
		seen.observe(element);
		const onVisibility = () => {
			if (!document.hidden && visible && !frame) frame = requestAnimationFrame(draw);
		};
		document.addEventListener('visibilitychange', onVisibility);

		// Real levels, newest first in the centre, mirrored outwards and smoothly interpolated across the horizon.
		const sample = (distance: number) => {
			const source = levels.current;
			const n = source.length;
			if (!n) return 0;
			const position = Math.min(n - 1, distance * (n - 1) * 1.6);
			const index = Math.floor(position);
			const t = position - index;
			const a = source[n - 1 - index] ?? 0;
			const b = source[n - 2 - index] ?? a;
			return a + (b - a) * t;
		};

		function draw(now: number) {
			frame = 0;
			if (!visible || document.hidden) return;
			const p = phaseRef.current;
			const t = (now - started) / 1000;
			context!.clearRect(0, 0, width, height);
			const mid = height / 2;
			const gap = compact ? 34 : 58; // room for Yuna's face in the centre
			const span = width / 2 - gap - 8;
			const audible = p === 'listening' || p === 'hearing' || p === 'speaking';
			const moving = !reduced;
			let total = 0;
			const ink = theme === 'dark' ? [245, 243, 238] : [24, 22, 20];
			const champagne = theme === 'dark' ? [217, 199, 163] : [138, 111, 63];

			for (let i = 0; i < LINES; i++) {
				const side = i < LINES / 2 ? -1 : 1;
				const k = side < 0 ? LINES / 2 - 1 - i : i - LINES / 2; // 0 at the centre
				const d = k / (LINES / 2 - 1); // 0..1 outwards
				const x = width / 2 + side * (gap + d * span);
				const envelope = Math.pow(1 - d, 1.35);
				let target = compact ? 3 : 4;
				let glow = 0.18 + 0.22 * envelope;

				if (audible) {
					const level = sample(d);
					total += level;
					target += level * envelope * (compact ? 70 : 150) * (p === 'speaking' ? 1.1 : 1);
					glow += level * 0.7;
				} else if (p === 'thinking' || p === 'working') {
					// Light travels outwards from the face: a state indicator, deliberately unlike speech.
					const wave = moving ? (t * (p === 'thinking' ? 0.9 : 0.6)) % 1 : 0.35;
					const band = Math.exp(-Math.pow((d - wave) / 0.07, 2));
					target += band * (compact ? 10 : 22) * envelope + 2;
					glow += band * 0.6;
				} else if (p === 'question' || p === 'approval') {
					glow += 0.25 * envelope * (moving ? 0.6 + 0.4 * Math.sin(t * 2.2) : 1);
					target += 3 * envelope;
				} else if (p === 'offline') {
					glow = 0.1;
				} else if (moving) {
					// Resting: a very slow breath of brightness along the horizon (no height change, nothing audio-like).
					glow += 0.12 * envelope * (0.5 + 0.5 * Math.sin(t * 0.9 - d * 5));
				}
				heights[i] += (target - heights[i]) * (reduced ? 1 : 0.28);
				const h = Math.max(2, heights[i]);
				const tint = Math.max(0, 1 - d * 1.6);
				const r = Math.round(ink[0] + (champagne[0] - ink[0]) * tint * 0.7);
				const g = Math.round(ink[1] + (champagne[1] - ink[1]) * tint * 0.7);
				const b = Math.round(ink[2] + (champagne[2] - ink[2]) * tint * 0.7);
				const alpha = Math.min(1, glow) * (1 - Math.pow(d, 3) * 0.85);
				context!.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(3)})`;
				const w = compact ? 1.5 : 2;
				const y = mid - h / 2;
				context!.beginPath();
				context!.roundRect(x - w / 2, y, w, h, w / 2);
				context!.fill();
			}
			// The thin ring around the face breathes with the real sound energy.
			energy += ((audible ? total / LINES : 0) - energy) * 0.2;
			if (ring.current) ring.current.style.transform = `scale(${1 + Math.min(0.35, energy * 1.4)})`;
			if (ring.current) ring.current.style.opacity = String(0.35 + Math.min(0.65, energy * 3));
			frame = requestAnimationFrame(draw);
		}
		frame = requestAnimationFrame(draw);
		return () => {
			cancelAnimationFrame(frame);
			observer.disconnect();
			seen.disconnect();
			document.removeEventListener('visibilitychange', onVisibility);
			started = 0;
		};
	}, [reduced, theme, compact]);

	return (
		<div className={`h-voicefield ${compact ? 'is-compact' : ''} is-${phase}`} role="img" aria-label={label ?? `Yuna is ${phase}`}>
			<canvas ref={canvas} />
			<span className="h-voicefield-face">
				<span ref={ring} className="h-voicefield-ring" />
				<img src={`${import.meta.env.BASE_URL}yuna-mark-256.png`} alt="" draggable={false} />
			</span>
		</div>
	);
}
