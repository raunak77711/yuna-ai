import { ArrowDown, Mic } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useEffect, useState } from 'react';
import { yuna } from '../service';
import { PHASE_LABEL, useYuna } from '../store';
import { dur, ease, scrollToId, Shortcut, spring, StatusDot, Tag } from '../ui';
import { VoiceField } from '../VoiceField';

// Examples of things to say. Shown as examples, never as something that happened. Each one maps to a real route:
// open_app, play_music, find_files, the form controller, read_selection and set_volume.
const EXAMPLES = ['Hey Yuna, open Spotify.', 'Play Pearls by Sade.', 'Find my latest assignment.', 'Fill out this application.', 'Explain the text I’ve selected.', 'Volume अलि कम गर न।'];

const LINES = [['Your', 'computer.'], ['Just', 'ask.']];

export function Hero({ theme }: { theme: 'dark' | 'light' }) {
	const { phase, levels, assistant, status, settings } = useYuna();
	const reduce = !!useReducedMotion();
	const [example, setExample] = useState(0);
	useEffect(() => {
		const timer = setInterval(() => setExample((i) => (i + 1) % EXAMPLES.length), 3200);
		return () => clearInterval(timer);
	}, []);
	const accelerator = status.hotkey.accelerator || settings.hotkey;
	const heard = assistant.transcript && phase !== 'offline';
	let word = 0;
	return (
		<section id="overview" className="h-hero" aria-labelledby="hero-title">
			<div className="h-hero-glow" aria-hidden="true" />
			<motion.p className="h-label" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: dur.slow, ease, delay: 0.1 }}>
				Your computer. Reimagined.
			</motion.p>
			<h1 id="hero-title" className="h-hero-title">
				{LINES.map((line, l) => (
					<span key={l} className="h-hero-line">
						{line.map((w) => {
							const i = word++;
							return (
								<motion.span
									key={w}
									className={`h-hero-word ${l === 1 ? 'is-soft' : ''}`}
									initial={reduce ? { opacity: 0 } : { opacity: 0, y: '0.42em', filter: 'blur(10px)' }}
									animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
									transition={{ duration: dur.story, ease, delay: 0.18 + i * 0.09 }}
								>
									{w}
								</motion.span>
							);
						})}
					</span>
				))}
			</h1>
			<motion.p className="h-hero-copy" initial={{ opacity: 0, y: reduce ? 0 : 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: dur.slow, ease, delay: 0.6 }}>
				Meet Yuna, your voice-first AI companion that understands your screen, controls your computer and turns everyday requests into real actions.
			</motion.p>
			<motion.div className="h-hero-actions" initial={{ opacity: 0, y: reduce ? 0 : 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: dur.slow, ease, delay: 0.72 }}>
				<motion.button className="h-btn is-primary" whileHover={reduce ? undefined : { y: -1 }} whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.talk()} disabled={!yuna.connected} title={yuna.connected ? undefined : 'Available in the Yuna desktop app'}>
					<Mic size={16} strokeWidth={1.8} aria-hidden="true" />
					Talk to Yuna
				</motion.button>
				<motion.button className="h-btn is-ghost" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => scrollToId('capabilities')}>
					Explore capabilities
					<ArrowDown size={15} strokeWidth={1.6} aria-hidden="true" />
				</motion.button>
				<span className="h-hero-shortcut">
					<Shortcut accelerator={accelerator} />
					<span className="h-muted">tap to show · hold to talk</span>
				</span>
			</motion.div>

			<motion.div className="h-hero-stage" initial={{ opacity: 0, scale: reduce ? 1 : 0.98 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 1.2, ease, delay: 0.5 }}>
				<VoiceField phase={phase} levels={levels} reduced={reduce || settings.reducedMotion === 'on'} theme={theme} />
				<div className="h-hero-state" aria-live="polite">
					<span className="h-hero-state-live">
						<StatusDot phase={phase} />
						<span>{PHASE_LABEL[phase]}</span>
						{phase !== 'offline' && <Tag kind="live" />}
					</span>
					{heard ? (
						<span className="h-hero-heard" lang="mul">
							<span className="h-muted">You said</span> “{assistant.transcript}”
						</span>
					) : (
						<span className="h-hero-example">
							<Tag kind="example">Try saying</Tag>
							<span className="h-example-slot">
								<AnimatePresence mode="wait" initial={false}>
									<motion.span
										key={example}
										lang="mul"
										className="h-example-text"
										initial={{ opacity: 0, y: reduce ? 0 : 10 }}
										animate={{ opacity: 1, y: 0 }}
										exit={{ opacity: 0, y: reduce ? 0 : -10 }}
										transition={{ duration: dur.base, ease }}
									>
										“{EXAMPLES[example]}”
									</motion.span>
								</AnimatePresence>
							</span>
						</span>
					)}
				</div>
			</motion.div>
		</section>
	);
}
