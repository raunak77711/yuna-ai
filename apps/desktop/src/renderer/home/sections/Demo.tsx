import { Check, Loader, Play, Search } from 'lucide-react';
import { AnimatePresence, motion, useMotionValueEvent, useReducedMotion, useScroll, useSpring } from 'motion/react';
import { useEffect, useRef, useState } from 'react';
import { CapsuleView, CardView } from '../../components/Capsule';
import { illustrativeLevels, mockView, noActions } from '../mock';
import { yuna } from '../service';
import { PHASE_LABEL, useYuna } from '../store';
import { dur, ease, Reveal, SectionHead, spring, StatusDot, Tag } from '../ui';
import { VoiceField } from '../VoiceField';

// The six steps are the real path of "play Pearls by Sade": the router picks play_music, Yuna says it's looking,
// opens YouTube in the Yuna browser ("Finding it on YouTube"), picks the result, checks the video is really playing,
// then answers with the title. The preview animates that path; Live sends the request to the agent.
const STEPS = [
	['Listens', 'Your words are captured while you hold Ctrl + Space, or after “Hey Yuna”.'],
	['Understands', 'A local router recognises the request first; Gemini plans anything it can’t.'],
	['Opens YouTube', 'In the Yuna browser: its own profile, never your personal one.'],
	['Finds the song', 'Searches and picks the best match for the song and artist.'],
	['Verifies playback', 'Checks on the page that the video is actually playing.'],
	['Responds', 'Only then does Yuna say it’s done.'],
] as const;

export function Demo({ theme }: { theme: 'dark' | 'light' }) {
	const [mode, setMode] = useState<'preview' | 'live'>('preview');
	return (
		<section id="demo" className="h-section h-demo" aria-labelledby="demo-title">
			<SectionHead label="How it works" title={<span id="demo-title">From words to actions.</span>} lede="One sentence becomes a sequence of verified steps. Watch the path, or run it for real." />
			<Reveal className="h-demo-modes">
				<div className="h-segmented" role="tablist" aria-label="Demonstration mode">
					{(['preview', 'live'] as const).map((m) => (
						<button key={m} role="tab" aria-selected={mode === m} className={mode === m ? 'is-active' : ''} onClick={() => setMode(m)}>
							{mode === m && <motion.span layoutId="demo-mode" className="h-segmented-pill" transition={spring} />}
							<span>{m === 'preview' ? 'Preview demonstration' : 'Live demonstration'}</span>
						</button>
					))}
				</div>
				<p className="h-muted h-small">{mode === 'preview' ? 'A safe illustration. Nothing runs on your computer.' : 'Sends a real request to Yuna. Results come from the agent, as they happen.'}</p>
			</Reveal>
			{mode === 'preview' ? <PreviewStory theme={theme} /> : <LiveRun />}
		</section>
	);
}

function PreviewStory({ theme }: { theme: 'dark' | 'light' }) {
	const track = useRef<HTMLDivElement>(null);
	const { scrollYProgress } = useScroll({ target: track, offset: ['start start', 'end end'] });
	const progress = useSpring(scrollYProgress, { stiffness: 200, damping: 30 });
	const [step, setStep] = useState(0);
	useMotionValueEvent(scrollYProgress, 'change', (p) => setStep(Math.min(STEPS.length - 1, Math.max(0, Math.floor(p * STEPS.length * 0.999)))));
	const reduce = !!useReducedMotion();

	const goTo = (index: number) => {
		const element = track.current;
		if (!element) return;
		const top = element.getBoundingClientRect().top + window.scrollY;
		const travel = element.offsetHeight - window.innerHeight;
		window.scrollTo({ top: top + (travel * (index + 0.5)) / STEPS.length, behavior: reduce ? 'auto' : 'smooth' });
	};

	return (
		<div ref={track} className="h-demo-track" style={{ height: `${STEPS.length * 70 + 60}vh` }}>
			<div className="h-demo-sticky">
				<ol className="h-steps" aria-label="Steps">
					<motion.span className="h-steps-progress" style={{ scaleY: progress }} aria-hidden="true" />
					{STEPS.map(([title, text], i) => (
						<li key={title} className={`h-step ${i === step ? 'is-active' : i < step ? 'is-done' : ''}`}>
							<button onClick={() => goTo(i)} aria-current={i === step ? 'step' : undefined}>
								<span className="h-step-num">{String(i + 1).padStart(2, '0')}</span>
								<span className="h-step-body">
									<span className="h-step-title">{title}</span>
									<AnimatePresence initial={false}>
										{i === step && (
											<motion.span className="h-step-text" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} transition={{ duration: dur.base, ease }}>
												{text}
											</motion.span>
										)}
									</AnimatePresence>
								</span>
							</button>
						</li>
					))}
				</ol>
				<div className="h-stage-frame" inert>
					<div className="h-stage-bar">
						<span className="h-dots" aria-hidden="true">
							<i />
							<i />
							<i />
						</span>
						<span className="h-stage-title">“Hey Yuna, play Pearls by Sade.”</span>
						<Tag kind="preview" />
					</div>
					<div className="h-stage-body">
						<AnimatePresence mode="wait">
							<motion.div
								key={step}
								className="h-stage-scene"
								initial={{ opacity: 0, y: reduce ? 0 : 18, filter: reduce ? 'none' : 'blur(6px)' }}
								animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
								exit={{ opacity: 0, y: reduce ? 0 : -12, filter: reduce ? 'none' : 'blur(4px)' }}
								transition={{ duration: dur.base + 0.1, ease }}
							>
								<Scene step={step} theme={theme} reduce={reduce} />
							</motion.div>
						</AnimatePresence>
					</div>
				</div>
			</div>
		</div>
	);
}

function Scene({ step, theme, reduce }: { step: number; theme: 'dark' | 'light'; reduce: boolean }) {
	const levels = useRef<number[]>(Array(11).fill(0));
	useEffect(() => {
		if (step !== 0 && step !== 5) return;
		let frame = 0;
		const start = performance.now();
		const tick = (now: number) => {
			levels.current = illustrativeLevels((now - start) / 1000);
			frame = requestAnimationFrame(tick);
		};
		frame = requestAnimationFrame(tick);
		return () => cancelAnimationFrame(frame);
	}, [step]);

	switch (step) {
		case 0:
			return (
				<div className="h-scene-listen">
					<VoiceField phase="hearing" levels={levels} reduced={reduce} theme={theme} compact label="Illustration of Yuna listening" />
					<Typed text="Hey Yuna, play Pearls by Sade." />
				</div>
			);
		case 1:
			return (
				<dl className="h-scene-parse">
					{[
						['Intent', 'play_music'],
						['Where', 'YouTube · Yuna browser'],
						['Song', 'Pearls'],
						['Artist', 'Sade'],
						['Route', 'local router · no model call needed'],
					].map(([k, v], i) => (
						<motion.div key={k} initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ duration: dur.base, ease, delay: 0.08 * i }}>
							<dt>{k}</dt>
							<dd>{v}</dd>
						</motion.div>
					))}
				</dl>
			);
		case 2:
			return (
				<div className="h-scene-browser">
					<div className="h-mini-browser">
						<div className="h-mini-tabs">
							<span className="h-mini-tab is-active">YouTube</span>
							<span className="h-mini-profile">Yuna Managed Browser</span>
						</div>
						<div className="h-mini-address">youtube.com</div>
						<motion.div className="h-mini-load" initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: 1.4, ease }} />
						<div className="h-mini-page">
							<span className="h-skel w60" />
							<span className="h-skel w80" />
							<span className="h-skel w40" />
						</div>
					</div>
				</div>
			);
		case 3:
			return (
				<div className="h-scene-results">
					<div className="h-mini-search">
						<Search size={14} aria-hidden="true" /> Sade Pearls
					</div>
					{['Pearls · Sade', 'Pearls (Live) · Sade', 'Sade · Greatest Hits'].map((title, i) => (
						<motion.div key={title} className={`h-result ${i === 0 ? 'is-pick' : ''}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: dur.base, ease, delay: 0.1 * i }}>
							<span className="h-thumb" />
							<span>{title}</span>
							{i === 0 && <motion.span className="h-pick-ring" layoutId="pick" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5 }} />}
						</motion.div>
					))}
				</div>
			);
		case 4:
			return (
				<div className="h-scene-verify">
					<div className="h-player">
						<span className="h-player-art" />
						<div className="h-player-meta">
							<strong>Pearls</strong>
							<span className="h-muted">Sade</span>
						</div>
						<Play size={18} aria-hidden="true" />
					</div>
					<div className="h-player-bar">
						<motion.span initial={{ scaleX: 0.02 }} animate={{ scaleX: 0.18 }} transition={{ duration: 3, ease: 'linear' }} />
					</div>
					<motion.p className="h-verify" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: dur.base, ease, delay: 0.7 }}>
						<Check size={15} aria-hidden="true" /> The video is playing, checked on the page
					</motion.p>
				</div>
			);
		default:
			return (
				<div className="h-scene-reply">
					<CardView card={{ kind: 'reply', text: 'Playing Pearls by Sade.' }} view={mockView({ interaction: 'speaking' })} actions={noActions} />
					<CapsuleView view={mockView({ interaction: 'speaking', levels: levels.current.length ? levels.current : Array(11).fill(0.4), card: { kind: 'reply', text: '' } })} actions={noActions} />
				</div>
			);
	}
}

function Typed({ text }: { text: string }) {
	const [count, setCount] = useState(0);
	useEffect(() => {
		setCount(0);
		const timer = setInterval(() => setCount((c) => (c >= text.length ? c : c + 1)), 38);
		return () => clearInterval(timer);
	}, [text]);
	return (
		<p className="h-typed" aria-label={text}>
			{text.slice(0, count)}
			<span className="h-caret" aria-hidden="true" />
		</p>
	);
}

// ---- Live: a real request through the agent, with real progress. Nothing here is simulated.

const LIVE_COMMANDS = [
	{ text: 'Play Pearls by Sade', note: 'Opens YouTube in the Yuna browser and plays music out loud.' },
	{ text: 'आज Kathmandu को weather कस्तो छ?', note: 'Asks Open-Meteo for today’s weather. Nothing on screen changes.' },
	{ text: 'Volume अलि कम गर न', note: 'Turns the Windows volume down a little.' },
];

function LiveRun() {
	const { status, phase, log, assistant } = useYuna();
	const [choice, setChoice] = useState(0);
	const [runAt, setRunAt] = useState<number | null>(null);
	const ready = status.connection === 'connected';
	const entries = runAt ? log.filter((e) => e.at >= runAt - 500) : [];
	const run = async () => {
		setRunAt(Date.now());
		await yuna.say(LIVE_COMMANDS[choice].text);
	};
	return (
		<Reveal className="h-live-demo">
			<div className="h-live-demo-left">
				<p className="h-label">Choose a request</p>
				<div className="h-live-choices" role="radiogroup" aria-label="Request to run">
					{LIVE_COMMANDS.map((c, i) => (
						<button key={c.text} role="radio" aria-checked={choice === i} className={`h-live-choice ${choice === i ? 'is-active' : ''}`} onClick={() => setChoice(i)}>
							<span lang="mul">“{c.text}”</span>
							<span className="h-muted h-small">{c.note}</span>
						</button>
					))}
				</div>
				<motion.button className="h-btn is-primary" whileTap={{ scale: 0.97 }} transition={spring} disabled={!ready} onClick={run}>
					Run it for real
				</motion.button>
				{!ready && <p className="h-warn h-small">Yuna’s service isn’t connected, so nothing can run. {status.agentDetail}</p>}
				<p className="h-muted h-small">Typed requests skip the listening step. Hold {status.hotkey.accelerator.replace('Control', 'Ctrl') || 'Ctrl+Space'} to say it instead.</p>
			</div>
			<div className="h-live-demo-right" aria-live="polite">
				<div className="h-live-head">
					<span className="h-hero-state-live">
						<StatusDot phase={phase} />
						{PHASE_LABEL[phase]}
						{assistant.busyLabel && <span className="h-muted">· {assistant.busyLabel}</span>}
					</span>
					{phase !== 'offline' && <Tag kind="live">From the agent</Tag>}
				</div>
				{entries.length === 0 ? (
					<p className="h-muted h-live-empty">{runAt ? <><Loader className="h-spin" size={14} aria-hidden="true" /> Waiting for Yuna…</> : 'Run a request to see each real step here, as it happens.'}</p>
				) : (
					<ol className="h-timeline">
						<AnimatePresence initial={false}>
							{entries.map((e) => (
								<motion.li key={e.id} className={`h-tl is-${e.kind}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: dur.base, ease }}>
									<span className="h-tl-kind">{e.kind === 'you' ? 'You' : e.kind === 'step' ? 'Step' : e.kind === 'progress' ? 'Progress' : e.kind === 'error' ? 'Problem' : 'Yuna'}</span>
									<span className="h-tl-text" lang="mul">{e.text}</span>
									<time className="h-tl-time">{new Date(e.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</time>
								</motion.li>
							))}
						</AnimatePresence>
					</ol>
				)}
			</div>
		</Reveal>
	);
}
