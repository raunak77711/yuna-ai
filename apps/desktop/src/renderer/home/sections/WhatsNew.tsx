import { Camera, FileText, HandHelping, OctagonX, Send, Telescope, Timer, Volume2 } from 'lucide-react';
import { useInView } from 'motion/react';
import { type ReactNode, useRef } from 'react';
import { Kbd, Reveal, SectionHead } from '../ui';

// What arrived most recently, shown the same way as the rest of the page: what to say, what she does, and the honest
// limit where there is one. The four visuals are CSS illustrations (labelled as such); they pause off-screen and, with
// reduced motion, rest on their final frame.

const FEATURED: Array<{ id: string; title: string; say: string; text: string; visual: ReactNode }> = [
	{ id: 'cursor', title: 'Her own cursor', say: 'Show me where the search box is', text: 'Yuna’s cursor flies to it and boxes it. Your mouse doesn’t move.', visual: <CursorVisual /> },
	{ id: 'zoom', title: 'Glass zoom', say: 'Magnify the search box', text: 'A glass lens, six numbered sections, or straight to the thing you name.', visual: <ZoomVisual /> },
	{ id: 'board', title: 'Drawing board', say: 'Explain how rain works with a drawing', text: 'Shapes and diagrams drawn step by step while she explains. Better with Gemini.', visual: <BoardVisual /> },
	{ id: 'model', title: '3D models', say: 'Show me a 3D model of a rocket', text: 'Drag to turn it, scroll to zoom, click a part for its name.', visual: <ModelVisual /> },
];

const MORE: Array<{ icon: ReactNode; title: string; say?: string; keys?: string[]; text: string }> = [
	{ icon: <Telescope size={18} strokeWidth={1.6} />, title: 'Background research', say: 'Research solar panels', text: 'She works while you carry on and saves a Word report with its sources.' },
	{ icon: <FileText size={18} strokeWidth={1.6} />, title: 'Word and PDF files', say: 'Write a PDF about healthy sleep', text: 'Saved in Documents\\Yuna, then opened for you.' },
	{ icon: <Camera size={18} strokeWidth={1.6} />, title: 'Camera countdown', say: 'Take a photo with the camera', text: 'Opens the Windows Camera app, counts 3, 2, 1 and presses the shutter.' },
	{ icon: <Send size={18} strokeWidth={1.6} />, title: 'Publishing, after your yes', say: 'Post hi on LinkedIn', text: 'Reads the draft aloud and presses Post only when you say yes. Email is drafted; sending stays your click.' },
	{ icon: <HandHelping size={18} strokeWidth={1.6} />, title: 'She asks first', say: 'Take a screenshot', text: 'With screen access off, she asks for it instead of failing. Only your yes turns it on; “turn off screen access” turns it off again.' },
	{ icon: <Timer size={18} strokeWidth={1.6} />, title: 'Everyday', say: 'Set a timer for 10 minutes', text: 'Timers, reminders, a to-do list and a small today widget.' },
	{ icon: <Volume2 size={18} strokeWidth={1.6} />, title: 'One voice at a time', text: 'Gemini and the offline voice never talk over each other.' },
	{ icon: <OctagonX size={18} strokeWidth={1.6} />, title: 'Stop from anywhere', keys: ['Ctrl', 'Alt', 'X'], text: 'Stops speech, tasks, the zoom and the board, from any app.' },
];

export function WhatsNew() {
	const grid = useRef<HTMLDivElement>(null);
	const playing = useInView(grid, { margin: '-10% 0px' });
	return (
		<section id="new" className="h-section" aria-labelledby="new-title">
			<SectionHead
				label="New in Yuna"
				title={<span id="new-title">She shows you, too.</span>}
				lede="Point, zoom, draw and write. Yuna can now show you where things are, explain with a drawing and make the document you asked for. Anything that sends or posts still waits for your yes."
			/>
			<div ref={grid} className={`h-new ${playing ? 'is-playing' : ''}`}>
				{FEATURED.map((f, i) => (
					<Reveal key={f.id} className={`h-new-tile is-${f.id}`} delay={i * 0.05}>
						<div className="h-new-vis" aria-hidden="true">
							{f.visual}
						</div>
						<div className="h-new-copy">
							<h3>{f.title}</h3>
							<p className="h-new-say">“{f.say}”</p>
							<p className="h-muted">{f.text}</p>
						</div>
					</Reveal>
				))}
			</div>
			<p className="h-new-caption h-small">The four pictures above are illustrations, not recordings.</p>
			<ul className="h-new-more">
				{MORE.map((m, i) => (
					<Reveal as="li" key={m.title} className="h-new-item" delay={(i % 4) * 0.04}>
						<span className="h-new-icon">{m.icon}</span>
						<div>
							<h3>{m.title}</h3>
							{m.say && <p className="h-new-say">“{m.say}”</p>}
							{m.keys && (
								<p className="h-new-say h-new-keys" aria-label={m.keys.join(' plus ')}>
									{m.keys.map((k) => (
										<Kbd key={k}>{k}</Kbd>
									))}
								</p>
							)}
							<p className="h-muted h-small">{m.text}</p>
						</div>
					</Reveal>
				))}
			</ul>
		</section>
	);
}

function CursorVisual() {
	return (
		<div className="nv-window">
			<div className="nv-side">
				<i />
				<i />
				<i />
				<i />
			</div>
			<div className="nv-main">
				<div className="nv-search">
					<span>Search</span>
				</div>
				<i className="nv-line w80" />
				<i className="nv-line w60" />
				<i className="nv-line w40" />
			</div>
			<span className="nv-ring" />
			<svg className="nv-you" viewBox="0 0 20 30" width="14" height="21">
				<path d="M0 0 L0 24 L6 18 L11 29 L16 27 L11 16 L19 16 Z" />
			</svg>
			<span className="nv-yuna">
				<svg viewBox="0 0 26 30" width="18" height="21">
					<path d="M0 0 L25 15 L13 17 L7 29 Z" />
				</svg>
				<b>Yuna</b>
			</span>
		</div>
	);
}

function ZoomVisual() {
	return (
		<div className="nv-zoom">
			{[1, 2, 3, 4, 5, 6].map((n) => (
				<span key={n} className={n === 5 ? 'is-picked' : undefined}>
					{n}
				</span>
			))}
			<span className="nv-lens">
				<b>5</b>
			</span>
		</div>
	);
}

function BoardVisual() {
	return (
		<svg className="nv-board" viewBox="0 0 300 130">
			<path className="nv-draw d1" d="M50 18 L86 82 L14 82 Z" pathLength={1} />
			<circle className="nv-draw d2" cx="150" cy="52" r="32" pathLength={1} />
			<rect className="nv-draw d3" x="220" y="22" width="60" height="60" rx="3" pathLength={1} />
			<text className="nv-label d1" x="50" y="112">
				listen
			</text>
			<text className="nv-label d2" x="150" y="112">
				think
			</text>
			<text className="nv-label d3" x="250" y="112">
				do
			</text>
		</svg>
	);
}

function ModelVisual() {
	return (
		<div className="nv-scene">
			<div className="nv-cube">
				<i className="f1" />
				<i className="f2" />
				<i className="f3" />
				<i className="f4" />
				<i className="f5" />
				<i className="f6" />
			</div>
			<span className="nv-shadow" />
		</div>
	);
}
