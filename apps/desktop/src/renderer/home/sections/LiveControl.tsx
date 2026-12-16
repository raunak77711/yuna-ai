import { AlertTriangle, ArrowUpRight, Mic, MicOff, RefreshCw, Square } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useEffect, useState } from 'react';
import { type Actions, CardView } from '../../components/Capsule';
import { cardForTask } from '../../components/view';
import { mockView } from '../mock';
import { type ActivityItem, api, yuna } from '../service';
import { PHASE_LABEL, useYuna } from '../store';
import { dur, ease, Reveal, SectionHead, spring, StatusDot, Tag } from '../ui';
import { VoiceField } from '../VoiceField';

const STATUS_TEXT: Record<string, string> = {
	completed: 'Done',
	partially_completed: 'Partly done',
	cancelled: 'Stopped',
	failed: 'Failed',
	blocked: 'Needed a hand',
	outcome_unknown: 'Not confirmed',
	running: 'Running',
	needs_input: 'Waiting for you',
	needs_approval: 'Waiting for approval',
	paused: 'Paused',
};

export function LiveControl({ onSettings, theme }: { onSettings: (tab?: string) => void; theme: 'dark' | 'light' }) {
	const { status, assistant, task, phase, levels, log, settings } = useYuna();
	const reduce = !!useReducedMotion();
	const [recent, setRecent] = useState<ActivityItem[]>([]);
	const load = () => void api.activity().then((items) => setRecent(items.slice(0, 6)));
	useEffect(load, [status.connection]);
	useEffect(() => {
		if (task && ['completed', 'cancelled', 'failed', 'blocked', 'outcome_unknown', 'partially_completed'].includes(task.status)) load();
	}, [task?.status]);

	// The real question and approval cards, wired to the real agent: answering here is the same as in the capsule.
	const card = cardForTask(task);
	const pending = card && (card.kind === 'question' || card.kind === 'approval') ? card : null;
	const actions: Actions = {
		stop: () => yuna.stopAll(),
		toggleMic: () => yuna.talk(),
		sleep: () => yuna.hideAssistant(),
		toggleExpand: () => undefined,
		hide: () => yuna.hideAssistant(),
		answer: (id, choice) => void yuna.answer(id, choice),
		approve: (id, approve) => void yuna.approve(id, approve),
		consent: (id, approve) => void yuna.consent(id, approve),
		confirm: (id, approve) => void yuna.confirm(id, approve),
		submitText: (text) => void yuna.say(text),
		continueTask: () => void yuna.continueTask(),
		openBrowser: () => yuna.openBrowser(),
		openSettings: () => onSettings(),
		retry: () => location.reload(),
		say: (text) => void yuna.say(text),
	};

	const problems: string[] = [];
	if (status.connection === 'offline') problems.push(status.agentDetail || 'Yuna’s service isn’t reachable yet. It starts with Docker; see the startup steps above.');
	if (status.connection === 'unauthorized') problems.push(status.agentDetail || 'Yuna’s settings file has no local token yet. Restart Yuna to create it.');
	if (status.connection === 'connected' && status.mode === 'local') problems.push('Gemini isn’t connected, so Yuna is in local mode: conversation, planning and screen looks are unavailable.');
	if (status.windows === 'unavailable') problems.push('The Windows helper isn’t built, so Windows actions are unavailable.');
	if (status.hotkey.detail) problems.push(status.hotkey.detail);
	const session = log.filter((e) => e.kind !== 'step').slice(-6).reverse();
	const running = !!task && ['running', 'needs_input', 'needs_approval', 'paused'].includes(task.status);
	const fields = task ? Object.values(task.fields) : [];
	const verified = fields.filter((f) => f.status === 'verified' || f.status === 'user_kept').length;

	return (
		<section id="activity" className="h-section" aria-labelledby="activity-title">
			<SectionHead label="Activity" title={<span id="activity-title">Yuna, right now.</span>} lede="The same live state as the floating assistant: what she’s doing, what she needs from you, and what she has done." />
			<div className="h-live-grid">
				<Reveal className="h-now">
					<div className="h-now-head">
						<span className="h-hero-state-live">
							<StatusDot phase={phase} />
							<strong>{PHASE_LABEL[phase]}</strong>
							{assistant.busyLabel && <span className="h-muted">· {assistant.busyLabel}</span>}
						</span>
						{phase !== 'offline' && <Tag kind="live" />}
					</div>
					<VoiceField phase={phase} levels={levels} reduced={reduce || settings.reducedMotion === 'on'} theme={theme} compact />
					<div className="h-now-body" aria-live="polite">
						{task && running ? (
							<div className="h-now-task">
								<p className="h-label">Active task</p>
								<p className="h-now-goal" lang="mul">{task.goal}</p>
								<p className="h-muted">{task.status_detail || STATUS_TEXT[task.status]}</p>
								{fields.length > 0 && (
									<div className="h-now-progress" role="progressbar" aria-valuemin={0} aria-valuemax={fields.length} aria-valuenow={verified}>
										<motion.span animate={{ scaleX: verified / Math.max(1, fields.length) }} transition={{ duration: dur.slow, ease }} />
									</div>
								)}
							</div>
						) : assistant.transcript || assistant.reply ? (
							<div className="h-now-task">
								{assistant.transcript && (
									<p lang="mul">
										<span className="h-muted">You said</span> “{assistant.transcript}”
									</p>
								)}
								{assistant.reply && <p className="h-now-goal" lang="mul">{assistant.reply}</p>}
							</div>
						) : (
							<p className="h-muted">Nothing running. Press {(status.hotkey.accelerator || settings.hotkey).replace('Control', 'Ctrl')} or talk to Yuna to start.</p>
						)}
						<AnimatePresence>
							{pending && (
								<motion.div className="h-real-card is-live" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: dur.base, ease }}>
									<p className="h-label">Pending input</p>
									<CardView key={(pending as any).questionId ?? (pending as any).approvalId} card={pending} view={mockView({ task, card: pending })} actions={actions} />
								</motion.div>
							)}
						</AnimatePresence>
					</div>
					<div className="h-now-actions">
						<motion.button className="h-btn is-primary is-small" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.talk()} disabled={!yuna.connected}>
							Talk to Yuna
						</motion.button>
						<motion.button className="h-btn is-small is-stop" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.stopAll()} disabled={!yuna.connected || (!running && assistant.interaction !== 'speaking')}>
							<Square size={13} aria-hidden="true" /> Stop
						</motion.button>
						<motion.button className="h-btn is-small is-ghost" whileTap={{ scale: 0.97 }} transition={spring} onClick={() => yuna.setMuted(!status.micMuted)} aria-pressed={status.micMuted} disabled={!yuna.connected}>
							{status.micMuted ? <MicOff size={14} aria-hidden="true" /> : <Mic size={14} aria-hidden="true" />}
							{status.micMuted ? 'Microphone muted' : assistant.micOn ? 'Microphone on' : 'Microphone off'}
						</motion.button>
					</div>
					{problems.length > 0 && (
						<ul className="h-problems">
							{problems.map((p) => (
								<li key={p}>
									<AlertTriangle size={14} aria-hidden="true" /> {p}
								</li>
							))}
						</ul>
					)}
				</Reveal>

				<div className="h-recent">
					<Reveal className="h-panel">
						<div className="h-panel-head">
							<h3>Recent actions</h3>
							<span className="h-panel-tools">
								<button className="h-icon-btn" onClick={load} aria-label="Refresh activity" title="Refresh">
									<RefreshCw size={14} />
								</button>
								<button className="h-link" onClick={() => onSettings('activity')}>
									All activity <ArrowUpRight size={13} aria-hidden="true" />
								</button>
							</span>
						</div>
						{recent.length === 0 ? (
							<p className="h-muted h-small">{status.connection === 'connected' ? 'No tasks yet.' : 'Connect Yuna’s service to see activity.'}</p>
						) : (
							<ul className="h-activity">
								{recent.map((item) => (
									<li key={`${item.task_id}-${item.at}`}>
										<span className={`h-badge is-${item.status}`}>{STATUS_TEXT[item.status] ?? item.status}</span>
										<span className="h-activity-text" lang="mul">{item.summary}</span>
										<time className="h-muted h-small">{relative(item.at)}</time>
									</li>
								))}
							</ul>
						)}
					</Reveal>
					<Reveal className="h-panel" delay={0.06}>
						<div className="h-panel-head">
							<h3>This session</h3>
							<span className="h-muted h-small">Since this window opened</span>
						</div>
						{session.length === 0 ? (
							<p className="h-muted h-small">Yuna’s words will appear here as she speaks.</p>
						) : (
							<ul className="h-session">
								{session.map((e) => (
									<li key={e.id} className={`is-${e.kind}`}>
										<span className="h-tl-kind">{e.kind === 'you' ? 'You' : e.kind === 'error' ? 'Problem' : e.kind === 'progress' ? 'Progress' : 'Yuna'}</span>
										<span lang="mul">{e.text}</span>
									</li>
								))}
							</ul>
						)}
					</Reveal>
				</div>
			</div>
		</section>
	);
}

export function relative(at: number): string {
	const seconds = Math.round((Date.now() - at) / 1000);
	if (seconds < 60) return 'just now';
	if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
	if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
	return new Date(at).toLocaleDateString();
}
