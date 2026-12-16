// Draws the glass: a live, magnified piece of the screen in a rounded pane with a bright rim, or the numbered sections.
import { around, LENS, panelFor, sectionBox, type Box, type Section, type ZoomState } from '../../shared/zoom';

const yuna = (window as any).yuna;
const canvas = document.getElementById('glass') as HTMLCanvasElement;
const g = canvas.getContext('2d')!;
const video = document.createElement('video');
video.muted = true;
let state: ZoomState | null = null;
let cursor = { x: 0, y: 0 };
let source = '';

async function watch(next: ZoomState): Promise<void> {
	if (next.mode === 'grid' || next.source === source) return;
	source = next.source;
	(video.srcObject as MediaStream | null)?.getTracks().forEach((track) => track.stop());
	const { width, height, scale } = next.screen;
	try {
		video.srcObject = await navigator.mediaDevices.getUserMedia({ audio: false, video: { mandatory: { chromeMediaSource: 'desktop', chromeMediaSourceId: next.source, maxWidth: Math.round(width * scale), maxHeight: Math.round(height * scale), maxFrameRate: 60 } } } as unknown as MediaStreamConstraints);
		await video.play();
		yuna.zoomDrawing(video.videoWidth, video.videoHeight);
	} catch {
		source = '';
		yuna.zoomFailed();
	}
}

const rounded = (box: Box, radius: number) => (g.beginPath(), g.roundRect(box.x, box.y, box.width, box.height, radius));

/** The pane itself: shadow, the magnified picture with its edge bent like thick glass, then the light on it. */
function glass(dest: Box, from: Box, radius: number, label?: string): void {
	g.save();
	g.shadowColor = 'rgba(0,0,0,.45)';
	g.shadowBlur = 42;
	g.shadowOffsetY = 16;
	g.fillStyle = 'rgba(20,24,34,.9)';
	rounded(dest, radius);
	g.fill();
	g.restore();

	const k = video.videoWidth / (state!.screen.width || 1); // picture pixels per screen point
	const draw = (spread: number) => {
		const w = from.width * spread;
		const h = from.height * spread;
		g.drawImage(video, (from.x - (w - from.width) / 2) * k, (from.y - (h - from.height) / 2) * k, w * k, h * k, dest.x, dest.y, dest.width, dest.height);
	};
	g.save();
	rounded(dest, radius);
	g.clip();
	if (video.videoWidth) {
		draw(1);
		// In the outer band the picture is pulled in from further out, as it is through the curved edge of a lens.
		const band = 14;
		rounded(dest, radius);
		g.roundRect(dest.x + band, dest.y + band, dest.width - band * 2, dest.height - band * 2, Math.max(radius - band, 6));
		g.clip('evenodd');
		draw(1.025);
		g.fillStyle = 'rgba(190,215,255,.10)';
		g.fillRect(dest.x, dest.y, dest.width, dest.height);
	}
	g.restore();

	g.save();
	rounded(dest, radius);
	g.clip();
	const shine = g.createLinearGradient(dest.x, dest.y, dest.x, dest.y + dest.height * 0.45);
	shine.addColorStop(0, 'rgba(255,255,255,.22)');
	shine.addColorStop(1, 'rgba(255,255,255,0)');
	g.fillStyle = shine;
	g.fillRect(dest.x, dest.y, dest.width, dest.height * 0.45);
	g.restore();

	const rim = g.createLinearGradient(dest.x, dest.y, dest.x + dest.width, dest.y + dest.height);
	rim.addColorStop(0, 'rgba(255,255,255,.95)');
	rim.addColorStop(0.45, 'rgba(255,255,255,.25)');
	rim.addColorStop(1, 'rgba(150,190,255,.85)');
	g.lineWidth = 2.5;
	g.strokeStyle = rim;
	rounded(dest, radius);
	g.stroke();
	g.lineWidth = 1;
	g.strokeStyle = 'rgba(0,0,0,.35)';
	rounded({ x: dest.x - 2, y: dest.y - 2, width: dest.width + 4, height: dest.height + 4 }, radius + 2);
	g.stroke();
	if (label) tag(label, dest.x + dest.width / 2, Math.max(dest.y - 24, 24));
}

function tag(text: string, x: number, y: number): void {
	g.font = '600 15px "Segoe UI", sans-serif';
	const width = g.measureText(text).width + 28;
	g.fillStyle = 'rgba(18,22,32,.88)';
	rounded({ x: x - width / 2, y: y - 15, width, height: 30 }, 15);
	g.fill();
	g.fillStyle = '#fff';
	g.textAlign = 'center';
	g.textBaseline = 'middle';
	g.fillText(text, x, y + 1);
}

function grid(width: number, height: number): void {
	const pane = (section: Section, text: string, centre: boolean) => {
		const cell = sectionBox(width, height, section);
		const box = { x: cell.x + 8, y: cell.y + 8, width: cell.width - 16, height: cell.height - 16 };
		if (!centre) {
			g.fillStyle = 'rgba(25,32,52,.34)';
			rounded(box, 22);
			g.fill();
		}
		g.lineWidth = 2;
		g.strokeStyle = centre ? 'rgba(255,214,110,.95)' : 'rgba(255,255,255,.75)';
		g.setLineDash(centre ? [10, 9] : []);
		rounded(box, 22);
		g.stroke();
		g.setLineDash([]);
		if (centre) return tag(text, width / 2, height / 2);
		g.fillStyle = 'rgba(18,22,32,.85)';
		g.beginPath();
		g.arc(cell.x + cell.width / 2, cell.y + cell.height / 2 - (section === '2' ? 60 : section === '5' ? -60 : 0), 46, 0, Math.PI * 2);
		g.fill();
		g.fillStyle = '#fff';
		g.font = '700 46px "Segoe UI", sans-serif';
		g.textAlign = 'center';
		g.textBaseline = 'middle';
		g.fillText(text, cell.x + cell.width / 2, cell.y + cell.height / 2 + 3 - (section === '2' ? 60 : section === '5' ? -60 : 0));
	};
	for (const section of ['1', '2', '3', '4', '5', '6'] as const) pane(section, section, false);
	pane('middle', 'middle', true);
	tag('Say “section 1” to “section 6”, or “middle”. “Stop zooming” closes this.', width / 2, height - 30);
}

function frame(): void {
	requestAnimationFrame(frame);
	const ratio = window.devicePixelRatio || 1;
	const width = window.innerWidth;
	const height = window.innerHeight;
	if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
		canvas.width = Math.round(width * ratio);
		canvas.height = Math.round(height * ratio);
		canvas.style.width = `${width}px`;
		canvas.style.height = `${height}px`;
	}
	g.setTransform(ratio, 0, 0, ratio, 0, 0);
	g.clearRect(0, 0, width, height);
	if (!state) return;
	g.imageSmoothingQuality = 'high';
	if (state.mode === 'grid') return grid(state.screen.width, state.screen.height);
	if (state.mode === 'lens') {
		const times = state.level / 100;
		const dest = { x: cursor.x - LENS.width / 2, y: cursor.y - LENS.height / 2, ...LENS };
		return glass(dest, around(cursor.x, cursor.y, LENS.width / times, LENS.height / times, state.screen), 40);
	}
	const panel = panelFor(state.view!, state.screen, state.level);
	glass(panel.dest, panel.source, 30, `${state.label || 'Zoom'} · ${state.level}%`);
}

yuna.on.zoom((next: ZoomState) => {
	state = next;
	void watch(next);
});
yuna.on.zoomCursor((next: { x: number; y: number }) => (cursor = next));
yuna.zoomReady();
requestAnimationFrame(frame);
