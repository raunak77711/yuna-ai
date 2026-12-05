import { EyeOff, Mic, MicOff, Power, Square } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useEffect, useState } from 'react';
import { yuna } from '../service';
import { useYuna } from '../store';
import { dur, ease, Reveal, SectionHead, spring } from '../ui';

const ROW = [
	{ id: 'Control', label: 'Ctrl', w: 1.4 },
	{ id: 'Super', label: 'Win', w: 1.2 },
	{ id: 'Alt', label: 'Alt', w: 1.2 },
	{ id: 'Space', label: '', w: 6.2 },
	{ id: 'AltRight', label: 'Alt', w: 1.2 },
	{ id: 'Menu', label: 'Menu', w: 1.2 },
	{ id: 'ControlRight', label: 'Ctrl', w: 1.4 },
];

export function ShortcutSection({ onSettings }: { onSettings: (tab?: string) => void }) {
	const { status, settings, activatedAt, task } = useYuna();
	const reduce = useReducedMotion();
	const accelerator = status.hotkey.accelerator || settings.hotkey;
	const parts = new Set(accelerator.split('+'));
	const [pressed, setPressed] = useState(false);
	const [confirmQuit, setConfirmQuit] = useState(false);

	// The real shortcut (or the wake phrase, tray or a button) summoned Yuna: the keys go down for a moment.
	useEffect(() => {
		if (!activatedAt) return;
		setPressed(true);
		const timer = setTimeout(() => setPressed(false), 650);
		return () => clearTimeout(timer);
	}, [activatedAt]);

	const lit = (id: string) => parts.has(id) && id !== 'Super';
	const running = !!task && ['running', 'needs_input', 'needs_approval', 'paused'].includes(task.status);
	return (
		<section id="shortcut" className="h-section" aria-labelledby="shortcut-title">
			<SectionHead label="Ctrl + Space" title={<span id="shortcut-title">One shortcut. Endless possibilities.</span>} lede="From any app, at any moment. Tap to bring Yuna up or put her away. Hold, speak, let go: she acts, or types what you said into the box you’re in." align="center" />
			<Reveal className="h-keyboard-wrap">
				<div className={`h-keyboard ${pressed ? 'is-pressed' : ''}`}>
					{ROW.map((key) => {
						const on = lit(key.id);
						const Tag = key.id === 'Space' ? motion.button : motion.span;
						return (
							<Tag
								key={key.id}
								className={`h-key ${on ? 'is-lit' : ''} ${key.id === 'Space' ? 'is-space' : ''}`}
								style={{ flexGrow: key.w }}
								animate={pressed && on && !reduce ? { y: 3, scale: 0.985 } : { y: 0, scale: 1 }}
								transition={spring}
								{...(key.id === 'Space'
									? { onClick: () => yuna.talk(), 'aria-label': 'Summon Yuna now', disabled: !yuna.connected, whileTap: { y: 3, scale: 0.985 } }
									: { 'aria-hidden': true })}
							>
								{key.id === 'Space' ? <span className="h-key-space-label">{yuna.connected ? 'Click to summon the real Yuna' : 'Space'}</span> : key.label}
							</Tag>
						);
					})}
				</div>
				<AnimatePresence>
					{pressed && (
						<motion.p className="h-key-toast" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: dur.fast, ease }}>
							Yuna is here
						</motion.p>
					)}
				</AnimatePresence>
				{status.hotkey.detail && <p className="h-warn h-small h-center">{status.hotkey.detail}</p>}
			</Reveal>

			<div className="h-tap-hold">
				<Reveal className="h-th">
					<p className="h-label">Tap</p>
					<h3>Show or hide</h3>
					<p className="h-muted">Yuna appears without taking focus from your app. Hiding her never cancels what she’s doing.</p>
				</Reveal>
				<Reveal className="h-th" delay={0.06}>
					<p className="h-label">Hold</p>
					<h3>Push to talk</h3>
					<p className="h-muted">Speak while holding, release when done. With a text box focused, your words are typed there; otherwise they’re a command.</p>
				</Reveal>
				<Reveal className="h-th" delay={0.12}>
					<p className="h-label">Change it</p>
					<h3>Your shortcut</h3>
					<p className="h-muted">
						While Yuna runs, the shortcut belongs to her everywhere, including code completion in some editors.{' '}
						<button className="h-link" onClick={() => onSettings('general')}>
							Pick another one
						</button>
						. Ctrl + Y is deliberately unused: it’s Redo in almost every app.
					</p>
				</Reveal>
			</div>

			<Reveal className="h-controls" delay={0.05}>
				<p className="h-label">Separate controls, on purpose</p>
				<div className="h-controls-row">
					<motion.button className="h-ctl" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.stopAll()} disabled={!yuna.connected}>
						<Square size={15} aria-hidden="true" />
						<span>
							Stop task
							<small>{running ? 'Something is running' : 'Nothing running now'}</small>
						</span>
					</motion.button>
					<motion.button className={`h-ctl ${status.micMuted ? 'is-on' : ''}`} whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.setMuted(!status.micMuted)} aria-pressed={status.micMuted} disabled={!yuna.connected}>
						{status.micMuted ? <MicOff size={15} aria-hidden="true" /> : <Mic size={15} aria-hidden="true" />}
						<span>
							{status.micMuted ? 'Unmute microphone' : 'Mute microphone'}
							<small>{status.micMuted ? 'Muted: Yuna can’t hear anything' : 'Yuna only listens when asked'}</small>
						</span>
					</motion.button>
					<motion.button className="h-ctl" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.hideAssistant()} disabled={!yuna.connected}>
						<EyeOff size={15} aria-hidden="true" />
						<span>
							Hide Yuna
							<small>Tasks keep running</small>
						</span>
					</motion.button>
					{confirmQuit ? (
						<div className="h-ctl is-danger is-confirm" role="group" aria-label="Confirm quit">
							<span>
								Quit Yuna?
								<small>{running ? 'The running task will be stopped.' : 'The shortcut stops working until you start her again.'}</small>
							</span>
							<button className="h-btn is-small is-danger" onClick={() => yuna.quit()} autoFocus>
								Quit
							</button>
							<button className="h-btn is-small is-ghost" onClick={() => setConfirmQuit(false)}>
								Cancel
							</button>
						</div>
					) : (
						<motion.button className="h-ctl is-danger" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => setConfirmQuit(true)} disabled={!yuna.connected}>
							<Power size={15} aria-hidden="true" />
							<span>
								Quit Yuna
								<small>Closes everything</small>
							</span>
						</motion.button>
					)}
				</div>
			</Reveal>
		</section>
	);
}
