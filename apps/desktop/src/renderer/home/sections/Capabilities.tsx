import { AppWindow, Check, FileText, Globe, Monitor, Music2, Pause, Volume1, Workflow } from 'lucide-react';
import { AnimatePresence, motion, useInView, useReducedMotion } from 'motion/react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { CardView } from '../../components/Capsule';
import { mockView, noActions, questionCard } from '../mock';
import { type Availability, dur, ease, Reveal, SectionHead, Tag } from '../ui';

function useCycle(length: number, ms: number, active: boolean) {
	const [index, setIndex] = useState(0);
	useEffect(() => {
		if (!active) return;
		const timer = setInterval(() => setIndex((i) => (i + 1) % length), ms);
		return () => clearInterval(timer);
	}, [length, ms, active]);
	return index;
}

function Card({ className, title, tag, note, children, text, delay = 0 }: { className: string; title: string; tag: Availability; note?: ReactNode; children: ReactNode; text: ReactNode; delay?: number }) {
	return (
		<Reveal className={`h-bento-card ${className}`} delay={delay}>
			<div className="h-bento-visual" inert>
				{children}
			</div>
			<div className="h-bento-copy">
				<div className="h-bento-title-row">
					<h3>{title}</h3>
					<Tag kind={tag} />
				</div>
				<p>{text}</p>
				{note && <p className="h-bento-note">{note}</p>}
			</div>
		</Reveal>
	);
}

export function Capabilities() {
	return (
		<section id="capabilities" className="h-section" aria-labelledby="cap-title">
			<SectionHead label="Capabilities" title={<span id="cap-title">More than a conversation.</span>} lede="Yuna doesn’t just answer. She acts on Windows, in a browser of her own and through verified services, and she tells you when something isn’t possible." />
			<div className="h-bento">
				<Card className="span-7 is-tall" title="Computer control" tag="available" text="Open and switch apps, find and open files and folders, change the volume, control media and type or tidy text in the app you’re in. Every action goes through a typed allowlist; there is no “run a command” tool.">
					<ComputerVisual />
				</Card>
				<Card className="span-5" title="Screen intelligence" tag="gemini" delay={0.06} text="Ask where something is and Yuna points at it on screen. Select text and she can read, explain or rewrite it." note="Explaining a whole screen at once isn’t supported yet.">
					<ScreenVisual />
				</Card>
				<Card className="span-5" title="Browser automation" tag="available" text="Fills forms in the Yuna browser on sites you allow, asks for what’s missing, and submits only after you approve. Plays music on YouTube and opens websites." note="Multi-step research workflows: not yet.">
					<FormVisual />
				</Card>
				<Card className="span-7" title="Natural voice" tag="available" delay={0.06} text="Talk the way you talk: English, नेपाली or both in one sentence. Correct yourself mid-request, or say “stop” or “रोक” at any time." note="Interrupting Yuna while she speaks is experimental: not yet re-tested with a real microphone.">
					<VoiceVisual />
				</Card>
				<Card className="span-4" title="Adaptive assistance" tag="available" text="When information is missing, Yuna asks instead of guessing. This is the real question card the floating assistant shows.">
					<div className="h-real-card">
						<CardView card={questionCard} view={mockView({})} actions={noActions} />
					</div>
				</Card>
				<Card className="span-4" title="Memory and workflows" tag="available" delay={0.06} text="Yuna remembers only what you ask her to, encrypted on this computer. Say “remember how you did that” to save a form workflow, minus your personal values.">
					<MemoryVisual />
				</Card>
				<Card className="span-4" title="Intelligent execution" tag="available" delay={0.12} text="Each request takes the most direct reliable route: a native Windows action, the Yuna browser, a look at the screen, or a verified API.">
					<RouteVisual />
				</Card>
			</div>
		</section>
	);
}

const COMPUTER_STEPS = [
	{ say: 'Open VS Code', app: 1, volume: 62, media: true },
	{ say: 'Volume अलि कम गर न', app: -1, volume: 44, media: true },
	{ say: 'Pause the music', app: -1, volume: 44, media: false },
	{ say: 'Find my latest presentation', app: -1, volume: 44, media: false, file: true },
];

function ComputerVisual() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-10% 0px' });
	const reduce = useReducedMotion();
	const i = useCycle(COMPUTER_STEPS.length, 2600, inView && !reduce);
	const s = COMPUTER_STEPS[i];
	return (
		<div ref={ref} className="h-vis-computer">
			<div className="h-vis-say">
				<Tag kind="example" />
				<AnimatePresence mode="wait">
					<motion.span key={s.say} lang="mul" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: dur.base, ease }}>
						“{s.say}”
					</motion.span>
				</AnimatePresence>
			</div>
			<div className="h-vis-apps">
				{['Spotify', 'VS Code', 'Word', 'Notepad'].map((name, k) => (
					<motion.span key={name} className={`h-appchip ${s.app === k ? 'is-on' : ''}`} animate={{ y: s.app === k ? -4 : 0 }} transition={{ duration: dur.base, ease }}>
						<AppWindow size={16} strokeWidth={1.5} aria-hidden="true" />
						{name}
					</motion.span>
				))}
			</div>
			<div className="h-vis-row">
				<Volume1 size={16} strokeWidth={1.5} aria-hidden="true" />
				<div className="h-vis-slider">
					<motion.span animate={{ scaleX: s.volume / 100 }} transition={{ duration: dur.slow, ease }} />
				</div>
				<span className="h-mono">{s.volume}</span>
			</div>
			<div className="h-vis-row">
				{s.media ? <Music2 size={16} strokeWidth={1.5} aria-hidden="true" /> : <Pause size={16} strokeWidth={1.5} aria-hidden="true" />}
				<span className="h-muted">{s.media ? 'Pearls · Sade' : 'Paused'}</span>
			</div>
			<AnimatePresence>
				{s.file && (
					<motion.div className="h-vis-file" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: dur.base, ease }}>
						<FileText size={16} strokeWidth={1.5} aria-hidden="true" /> Thesis defence.pptx <span className="h-muted">· Documents · today</span>
					</motion.div>
				)}
			</AnimatePresence>
		</div>
	);
}

function ScreenVisual() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-10% 0px' });
	const reduce = useReducedMotion();
	const i = useCycle(2, 2400, inView && !reduce);
	return (
		<div ref={ref} className="h-vis-screen">
			<div className="h-vis-window">
				<span className="h-skel w60" />
				<span className="h-skel w40" />
				<div className="h-vis-buttons">
					<span className="h-fake-btn">Cancel</span>
					<span className="h-fake-btn is-primary">Submit</span>
				</div>
				<motion.span className="h-point-ring" animate={i === 1 ? { opacity: 1, scale: 1 } : { opacity: 0, scale: 1.25 }} transition={{ duration: dur.slow, ease }}>
					<span className="h-point-label">Here’s Submit</span>
				</motion.span>
			</div>
			<p className="h-vis-say">
				<Tag kind="example" /> “Where’s the submit button?”
			</p>
		</div>
	);
}

const FIELDS = [
	['Full name', 'Asha Example'],
	['Email', 'asha@example.com'],
	['Programme', 'Computer Science'],
];

function FormVisual() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-10% 0px' });
	const reduce = useReducedMotion();
	const i = useCycle(FIELDS.length + 2, 1100, inView && !reduce);
	const filled = reduce ? FIELDS.length : Math.min(FIELDS.length, i);
	return (
		<div ref={ref} className="h-vis-form">
			{FIELDS.map(([label, value], k) => (
				<div key={label} className={`h-field ${k < filled ? 'is-filled' : k === filled ? 'is-focus' : ''}`}>
					<span className="h-field-label">{label}</span>
					<span className="h-field-value">{k < filled ? value : ''}</span>
					{k < filled && <Check size={14} className="h-field-check" aria-hidden="true" />}
				</div>
			))}
			<p className="h-muted h-small">Fictional demo profile · verified on the page · submits only after approval</p>
		</div>
	);
}

const SAYINGS = [
	['English', 'Find my latest assignment'],
	['नेपाली', 'Spotify खोल'],
	['Mixed', 'YouTube मा Pearls by Sade बजाऊ न'],
	['Correction', 'त्यो होइन, अर्को गीत'],
	['Stop', 'रोक'],
];

function VoiceVisual() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-10% 0px' });
	const reduce = useReducedMotion();
	const i = useCycle(SAYINGS.length, 1800, inView && !reduce);
	return (
		<div ref={ref} className="h-vis-voice">
			{SAYINGS.map(([kind, text], k) => (
				<motion.div key={kind} className={`h-saying ${k === i ? 'is-on' : ''}`} animate={{ opacity: k === i ? 1 : 0.45 }} transition={{ duration: dur.base, ease }}>
					<span className="h-saying-kind">{kind}</span>
					<span lang="mul">“{text}”</span>
				</motion.div>
			))}
		</div>
	);
}

function MemoryVisual() {
	return (
		<div className="h-vis-memory">
			<div className="h-mem">
				<span className="h-saying-kind">Remembered</span>
				<span>Favourite song · Pearls</span>
				<span className="h-muted h-small">you asked me to remember</span>
			</div>
			<div className="h-mem">
				<Workflow size={15} strokeWidth={1.5} aria-hidden="true" />
				<span>College application</span>
				<span className="h-muted h-small">steps only · no values</span>
			</div>
			<p className="h-vis-say">
				<Tag kind="example" /> “Run college application workflow”
			</p>
		</div>
	);
}

const ROUTES = [
	{ icon: Monitor, name: 'Windows action', detail: 'yuna-winhost' },
	{ icon: Globe, name: 'Yuna browser', detail: 'its own profile' },
	{ icon: AppWindow, name: 'Screen look', detail: 'Gemini vision' },
	{ icon: Check, name: 'Verified API', detail: 'Open-Meteo · Frankfurter · Wikipedia' },
];

function RouteVisual() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-10% 0px' });
	const reduce = useReducedMotion();
	const i = useCycle(ROUTES.length, 1600, inView && !reduce);
	return (
		<div ref={ref} className="h-vis-route">
			<span className="h-route-from">Your request</span>
			<div className="h-route-lanes">
				{ROUTES.map((r, k) => (
					<div key={r.name} className={`h-lane ${k === i ? 'is-on' : ''}`}>
						<span className="h-lane-line">{k === i && !reduce && <motion.i layoutId="route-pulse" className="h-lane-pulse" transition={{ duration: 0.5, ease }} />}</span>
						<r.icon size={15} strokeWidth={1.5} aria-hidden="true" />
						<span>{r.name}</span>
						<span className="h-muted h-small">{r.detail}</span>
					</div>
				))}
			</div>
		</div>
	);
}
