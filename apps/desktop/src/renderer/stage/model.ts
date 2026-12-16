// A small 3D view: solid shapes painted back to front on a canvas. Drag to turn, wheel to zoom, click a part to name it.
export interface Part {
	shape: 'box' | 'sphere' | 'cylinder' | 'cone' | 'pyramid';
	at: number[];
	size: number[];
	color: string;
	label?: string;
}
type Point = [number, number, number];
interface Face {
	points: Point[];
	part: Part;
}

/** The faces of one part. y points up. */
export function facesOf(part: Part): Face[] {
	const [x, y, z] = part.at;
	const [w, h, d] = part.size;
	const face = (points: Point[]): Face => ({ points, part });
	const at = (px: number, py: number, pz: number): Point => [x + (px * w) / 2, y + (py * h) / 2, z + (pz * d) / 2];
	if (part.shape === 'box') {
		const q = (a: number[], b: number[], c: number[], e: number[]) => face([a, b, c, e].map((p) => at(p[0], p[1], p[2])));
		return [
			q([-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]),
			q([1, -1, -1], [-1, -1, -1], [-1, 1, -1], [1, 1, -1]),
			q([1, -1, 1], [1, -1, -1], [1, 1, -1], [1, 1, 1]),
			q([-1, -1, -1], [-1, -1, 1], [-1, 1, 1], [-1, 1, -1]),
			q([-1, 1, 1], [1, 1, 1], [1, 1, -1], [-1, 1, -1]),
			q([-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1]),
		];
	}
	const sides = part.shape === 'pyramid' ? 4 : 18;
	const ring = (scale: number, height: number): Point[] =>
		Array.from({ length: sides }, (_, i) => {
			const angle = (2 * Math.PI * (i + (sides === 4 ? 0.5 : 0))) / sides;
			const reach = sides === 4 ? Math.SQRT2 : 1;
			return at(Math.cos(angle) * scale * reach, height, Math.sin(angle) * scale * reach);
		});
	const band = (low: Point[], high: Point[]) => low.map((p, i) => face([p, low[(i + 1) % sides], high[(i + 1) % sides], high[i]]));
	if (part.shape === 'sphere') {
		const rows = Array.from({ length: 11 }, (_, i) => -Math.PI / 2 + (Math.PI * i) / 10).map((a) => ring(Math.cos(a), Math.sin(a)));
		return rows.slice(1).flatMap((row, i) => band(rows[i], row));
	}
	const base = ring(1, -1);
	if (part.shape === 'cylinder') {
		const top = ring(1, 1);
		return [...band(base, top), face(top), face(base)];
	}
	const tip = at(0, 1, 0);
	return [...base.map((p, i) => face([p, base[(i + 1) % sides], tip])), face(base)];
}

let stop: (() => void) | null = null;

export function showModel(holder: HTMLElement, parts: Part[], picked: (label: string) => void): void {
	stop?.();
	stop = null;
	if (!parts.length) return;
	const canvas = document.createElement('canvas');
	holder.append(canvas);
	const g = canvas.getContext('2d')!;
	const faces = parts.flatMap(facesOf);
	const all = faces.flatMap((f) => f.points);
	const middle = [0, 1, 2].map((i) => (Math.min(...all.map((p) => p[i])) + Math.max(...all.map((p) => p[i]))) / 2);
	const radius = Math.max(...all.map((p) => Math.hypot(p[0] - middle[0], p[1] - middle[1], p[2] - middle[2]))) || 1;
	let turn = 0.6;
	let tilt = 0.4;
	let zoom = 1;
	let held: { x: number; y: number; moved: number } | null = null;
	let spinning = !matchMedia('(prefers-reduced-motion: reduce)').matches;
	let drawn: Array<{ shape: Path2D; part: Part }> = [];
	let frame = 0;

	const paint = () => {
		if (spinning && !held) turn += 0.006;
		const width = (canvas.width = canvas.clientWidth);
		const height = (canvas.height = canvas.clientHeight);
		const scale = (Math.min(width, height) * 0.42 * zoom) / radius;
		const view = (p: Point): Point => {
			const [x, y, z] = [p[0] - middle[0], p[1] - middle[1], p[2] - middle[2]];
			const rx = x * Math.cos(turn) + z * Math.sin(turn);
			const rz = -x * Math.sin(turn) + z * Math.cos(turn);
			return [width / 2 + rx * scale, height / 2 - (y * Math.cos(tilt) - rz * Math.sin(tilt)) * scale, y * Math.sin(tilt) + rz * Math.cos(tilt)];
		};
		const seen = faces.map((f) => ({ part: f.part, points: f.points.map(view) }));
		seen.sort((a, b) => a.points.reduce((s, p) => s + p[2], 0) / a.points.length - b.points.reduce((s, p) => s + p[2], 0) / b.points.length);
		drawn = seen.map(({ part, points }) => {
			const shape = new Path2D();
			points.forEach((p, i) => (i ? shape.lineTo(p[0], p[1]) : shape.moveTo(p[0], p[1])));
			shape.closePath();
			// Faces turned away from the light are darker, which is what makes it look solid.
			const [a, b, c] = points;
			const nx = (b[1] - a[1]) * (c[2] - a[2]) * scale - (b[2] - a[2]) * scale * (c[1] - a[1]);
			const ny = (b[2] - a[2]) * scale * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]) * scale;
			const nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
			const light = 0.55 + 0.45 * Math.abs((nx * 0.4 + ny * 0.6 + nz * 0.7) / (Math.hypot(nx, ny, nz) || 1));
			const rgb = [1, 3, 5].map((i) => Math.round(parseInt(part.color.slice(i, i + 2), 16) * Math.min(1, light)));
			g.fillStyle = g.strokeStyle = `rgb(${rgb.join(',')})`;
			g.fill(shape);
			g.stroke(shape);
			return { shape, part };
		});
		g.font = '15px Segoe UI, sans-serif';
		g.fillStyle = '#f5f3ee';
		g.textAlign = 'center';
		for (const part of parts) {
			if (!part.label) continue;
			const [px, py] = view([part.at[0], part.at[1] + part.size[1] / 2, part.at[2]]);
			g.fillText(part.label, px, py - 8);
		}
		frame = requestAnimationFrame(paint);
	};
	canvas.onpointerdown = (e) => {
		canvas.setPointerCapture(e.pointerId);
		held = { x: e.clientX, y: e.clientY, moved: 0 };
		spinning = false;
	};
	canvas.onpointermove = (e) => {
		if (!held) return;
		const dx = e.clientX - held.x;
		const dy = e.clientY - held.y;
		turn += dx * 0.01;
		tilt = Math.max(-1.4, Math.min(1.4, tilt + dy * 0.01));
		held = { x: e.clientX, y: e.clientY, moved: held.moved + Math.abs(dx) + Math.abs(dy) };
	};
	canvas.onpointerup = (e) => {
		if (held && held.moved < 4) {
			const hit = [...drawn].reverse().find((face) => g.isPointInPath(face.shape, e.offsetX, e.offsetY));
			if (hit) picked(hit.part.label ?? hit.part.shape);
		}
		held = null;
	};
	canvas.onwheel = (e) => {
		zoom = Math.max(0.4, Math.min(3, zoom * (e.deltaY < 0 ? 1.1 : 0.9)));
	};
	paint();
	stop = () => {
		cancelAnimationFrame(frame);
		canvas.remove();
	};
}
