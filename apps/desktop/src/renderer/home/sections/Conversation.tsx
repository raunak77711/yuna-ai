import { AnimatePresence, motion, useInView, useReducedMotion } from 'motion/react';
import { useEffect, useRef, useState } from 'react';
import { PHASE_LABEL, useYuna } from '../store';
import { dur, ease, Reveal, SectionHead, StatusDot, Tag } from '../ui';

// An example conversation, labelled as one. Where the agent has fixed wording (playing, next up) it is used here.
const SCRIPT: Array<{ who: 'you' | 'yuna'; text: string; note?: string }> = [
	{ who: 'you', text: 'YouTube मा Pearls by Sade बजाऊ न।', note: 'Mixed language' },
	{ who: 'yuna', text: 'Playing Pearls by Sade.' },
	{ who: 'you', text: 'त्यो होइन, अर्को गीत।', note: 'Follow-up, in context' },
	{ who: 'yuna', text: 'Next up: Pearls (Live).' },
	{ who: 'you', text: 'Fill this form using my profile.' },
	{ who: 'yuna', text: 'Which intake should I choose: Fall 2027 or Spring 2028?', note: 'Clarification' },
	{ who: 'you', text: 'Fall. Actually, choose the spring intake.', note: 'Correction' },
	{ who: 'yuna', text: 'Spring 2028 it is.' },
];

const POINTS = [
	['Natural conversation', 'No command syntax. Say it the way you’d ask a friend.'],
	['Context', '“That song”, “not that one”, “open the second one” refer back to what just happened.'],
	['Mixed language', 'English, नेपाली, romanised Nepali, or all three in one sentence.'],
	['Corrections', 'Change your mind mid-task; Yuna updates the field she already filled.'],
	['Clarification', 'Missing a detail? Yuna asks one short question instead of guessing.'],
	['Interruption', 'Start talking while Yuna speaks and she stops to listen. Experimental with Gemini Live.'],
];

export function Conversation() {
	const ref = useRef<HTMLDivElement>(null);
	const inView = useInView(ref, { margin: '-15% 0px' });
	const reduce = useReducedMotion();
	const [shown, setShown] = useState(reduce ? SCRIPT.length : 2);
	useEffect(() => {
		if (!inView || reduce) return;
		const timer = setInterval(() => setShown((n) => (n >= SCRIPT.length + 3 ? 2 : n + 1)), 1500);
		return () => clearInterval(timer);
	}, [inView, reduce]);
	const visible = SCRIPT.slice(Math.max(0, Math.min(shown, SCRIPT.length) - 5), Math.min(shown, SCRIPT.length));
	return (
		<section id="voice-section" className="h-section" aria-labelledby="voice-title">
			<SectionHead label="Voice & personality" title={<span id="voice-title">Speak naturally. Yuna understands.</span>} />
			<div className="h-convo-grid">
				<Reveal className="h-convo">
					<div className="h-convo-head">
						<Tag kind="example">Example conversation</Tag>
					</div>
					<div ref={ref} className="h-convo-body" inert>
						<AnimatePresence initial={false}>
							{visible.map((line) => (
								<motion.div
									key={line.text}
									layout={!reduce}
									className={`h-bubble is-${line.who}`}
									initial={{ opacity: 0, y: 14, scale: 0.98 }}
									animate={{ opacity: 1, y: 0, scale: 1 }}
									exit={{ opacity: 0, y: -10 }}
									transition={{ duration: dur.base, ease }}
								>
									{line.note && <span className="h-bubble-note">{line.note}</span>}
									<span lang="mul">{line.text}</span>
								</motion.div>
							))}
						</AnimatePresence>
					</div>
					<LiveVoiceStrip />
				</Reveal>
				<ul className="h-points">
					{POINTS.map(([title, text], i) => (
						<Reveal as="li" key={title} delay={i * 0.04} className="h-point">
							<h3>{title}</h3>
							<p className="h-muted">{text}</p>
						</Reveal>
					))}
				</ul>
			</div>
		</section>
	);
}

/** Real: the microphone or Yuna's own voice, from the floating assistant's levels. Flat when nothing is heard. */
export function LiveVoiceStrip() {
	const { phase, levels, assistant } = useYuna();
	const bars = useRef<HTMLSpanElement>(null);
	useEffect(() => {
		let frame = 0;
		const draw = () => {
			const element = bars.current;
			if (element && !document.hidden) {
				const values = levels.current;
				const children = element.children;
				const n = children.length;
				for (let i = 0; i < n; i++) {
					const d = Math.abs(i - (n - 1) / 2) / ((n - 1) / 2);
					const v = values[values.length - 1 - Math.min(values.length - 1, Math.floor(d * values.length))] ?? 0;
					(children[i] as HTMLElement).style.transform = `scaleY(${Math.max(0.12, Math.min(1, v * (1 - d * 0.5)))})`;
				}
			}
			frame = requestAnimationFrame(draw);
		};
		frame = requestAnimationFrame(draw);
		return () => cancelAnimationFrame(frame);
	}, []);
	const source = assistant.interaction === 'speaking' ? 'Yuna’s voice' : assistant.micOn ? 'Your microphone' : 'Microphone closed';
	return (
		<div className="h-voice-strip">
			<span className="h-hero-state-live">
				<StatusDot phase={phase} />
				{PHASE_LABEL[phase]}
			</span>
			<span ref={bars} className="h-strip-bars" aria-hidden="true">
				{Array.from({ length: 23 }, (_, i) => (
					<i key={i} />
				))}
			</span>
			<span className="h-muted h-small">{source}</span>
			{phase !== 'offline' && <Tag kind="live" />}
		</div>
	);
}
