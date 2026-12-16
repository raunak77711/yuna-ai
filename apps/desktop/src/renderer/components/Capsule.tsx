import { useEffect, useRef, useState } from 'react';
import { GlassOrb, Mark, Orb, Sparkle, VoiceWave, Waveform, Wings } from './Brand';
import { type CardModel, labelFor, type View } from './view';

export interface Actions {
	stop(): void;
	toggleMic(): void;
	toggleExpand(): void;
	hide(): void;
	sleep(): void; // hidden and silent until called by name
	answer(questionId: string, choice: string): void;
	approve(approvalId: string, approve: boolean): void;
	consent(consentId: string, approve: boolean): void;
	confirm(confirmId: string, approve: boolean): void;
	submitText(text: string): void;
	continueTask(): void;
	openBrowser(): void;
	openSettings(): void;
	retry(): void;
	say(text: string): void; // sends a typed command (e.g. "read it back")
}

const Icon = {
	stop: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4.5" y="4.5" width="7" height="7" rx="2" fill="currentColor" /></svg>,
	plus: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3 8h10" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>,
	send: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5L8 3l4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>,
	mic: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5.5" y="1.5" width="5" height="8.5" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M3 8a5 5 0 0 0 10 0M8 13v2" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>,
	micOff: <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5.5" y="1.5" width="5" height="8.5" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.5" /><path d="M3 8a5 5 0 0 0 10 0M8 13v2M2 2l12 12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>,
	hide: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8zM2.5 13.5l11-11" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>,
	chevron: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>,
	check: <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>,
};

export function CapsuleView({ view, actions }: { view: View; actions: Actions }) {
	const label = labelFor(view);
	const showWave = view.interaction === 'listening' || view.interaction === 'hearing' || view.interaction === 'speaking';
	const thinking = view.interaction === 'transcribing';
	const working = !!view.busyLabel && !thinking;
	const tone = view.connection !== 'connected' ? 'warn' : view.task?.status === 'completed' ? 'ok' : view.card?.kind === 'problem' ? 'warn' : '';
	const idle = !showWave && !thinking && !working && label === 'Yuna';
	return (
		<div className={`capsule interactive ${tone}`} role="toolbar" aria-label="Yuna" data-state={thinking ? 'thinking' : working ? 'working' : view.interaction}>
			<span className="capsule-mark">
				{thinking && <Orb />}
				{working ? <Wings size={30} label={view.busyLabel ?? 'Working'} /> : <Mark size={30} />}
			</span>
			<span className="capsule-status">
				<span key={label} className="capsule-label" lang="mul">
					{view.task?.status === 'completed' && <span className="ok-tick">{Icon.check}</span>}
					{label}
				</span>
				{showWave && <Waveform levels={view.levels} speaking={view.interaction === 'speaking'} label={view.interaction === 'speaking' ? 'Yuna speaking' : 'Microphone level'} />}
				{idle && view.hotkey && (
					<span className="capsule-hint">
						<kbd>{view.hotkey}</kbd> hold to talk
					</span>
				)}
			</span>
			<span className="capsule-actions">
				<button className={`icon-button ${view.micOn ? 'on' : ''}`} onClick={actions.toggleMic} aria-pressed={view.micOn} aria-label={view.micOn ? 'Stop listening' : 'Start listening'} title={view.micOn ? 'Stop listening' : 'Listen'}>
					{view.micOn ? Icon.mic : Icon.micOff}
				</button>
				<button className="icon-button" onClick={actions.sleep} aria-label="Hide Yuna until you say her name" title="Hide (say “Yuna” to bring me back)">
					{Icon.hide}
				</button>
				{view.canStop && (
					<button className="icon-button stop-ring" onClick={actions.stop} aria-label="Stop" title="Stop (say “stop” or “रोक”)">
						{Icon.stop}
					</button>
				)}
				{view.card && (
					<button className={`icon-button expand ${view.expanded ? 'open' : ''}`} onClick={actions.toggleExpand} aria-expanded={view.expanded} aria-label={view.expanded ? 'Collapse' : 'Show details'}>
						{Icon.chevron}
					</button>
				)}
			</span>
		</div>
	);
}

export function CardView({ card, view, actions }: { card: CardModel; view: View; actions: Actions }) {
	return (
		<section className={`card interactive card-${card.kind}`} aria-label="Yuna">
			{card.kind === 'question' && <QuestionCard card={card} actions={actions} />}
			{card.kind === 'approval' && <ApprovalCard card={card} actions={actions} />}
			{card.kind === 'consent' && <ConsentCard card={card} actions={actions} />}
			{card.kind === 'confirm' && <ConfirmCard card={card} actions={actions} />}
			{card.kind === 'reading' && <ReadingCard card={card} actions={actions} />}
			{card.kind === 'working' && <WorkingCard card={card} busy={view.busyLabel} />}
			{card.kind === 'receipt' && <ReceiptCard card={card} actions={actions} />}
			{card.kind === 'problem' && <ProblemCard card={card} actions={actions} />}
			{card.kind === 'paused' && (
				<>
					<h2 className="card-title">Paused</h2>
					<p className="card-text">{card.detail}</p>
					<div className="card-actions">
						<button className="button primary" onClick={actions.continueTask}>Continue</button>
						<button className="button" onClick={actions.stop}>Stop</button>
					</div>
				</>
			)}
			{card.kind === 'reply' && <p className="card-text reply">{card.text}</p>}
			{card.kind === 'palette' && <VoiceStage view={view} actions={actions} />}
		</section>
	);
}

function QuestionCard({ card, actions }: { card: Extract<CardModel, { kind: 'question' }>; actions: Actions }) {
	const [text, setText] = useState('');
	const many = card.choices.length > 6;
	// With choices shown as buttons, the spoken list after the question mark is redundant on screen.
	const title = card.choices.length && card.prompt.includes('?') ? `${card.prompt.split('?')[0]}?` : card.prompt;
	return (
		<>
			<p className="eyebrow">One thing I need</p>
			<h2 className="card-title">{title}</h2>
			{card.choices.length > 0 && (
				<div className={`choices ${many ? 'many' : ''}`} role="group" aria-label="Choices">
					{card.choices.map((choice) => (
						<button key={choice} className="choice" onClick={() => actions.answer(card.questionId, choice)}>
							{choice}
						</button>
					))}
				</div>
			)}
			<form
				className="answer-row"
				onSubmit={(event) => {
					event.preventDefault();
					if (text.trim()) actions.answer(card.questionId, text.trim());
				}}
			>
				<input className="text-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={card.choices.length ? 'Or type it…' : 'Type your answer…'} aria-label="Answer" />
			</form>
			<p className="hint">Or just say it.</p>
		</>
	);
}

function ConsentCard({ card, actions }: { card: Extract<CardModel, { kind: 'consent' }>; actions: Actions }) {
	const remaining = useCountdown(card.expiresAt);
	const keep = useRef<HTMLButtonElement>(null);
	useEffect(() => keep.current?.focus({ preventScroll: true }), [card.consentId]);
	return (
		<>
			<p className="eyebrow">Leaves this PC</p>
			<h2 className="card-title">{card.what === 'screenshot' ? 'Send a screenshot to Gemini?' : card.what === 'selected_text' ? 'Send the selected text to Gemini?' : 'Send this page’s text to Gemini?'}</h2>
			<p>{card.summary}. Nothing is sent unless you say yes.</p>
			<div className="card-actions">
				<button ref={keep} className="button primary" onClick={() => actions.consent(card.consentId, false)}>
					Keep it local
				</button>
				<button className="button" onClick={() => actions.consent(card.consentId, true)}>
					Send once
				</button>
			</div>
			<p className="hint">Say “yes” or “no”. {remaining > 0 ? `No answer in ${remaining}s means no.` : 'Not sent.'}</p>
		</>
	);
}

// Yes/no for an action outside a form (Recycle Bin, cart, clipboard): exactly what will happen, then the choice. The safe
// answer has the focus; silence is a no.
function ConfirmCard({ card, actions }: { card: Extract<CardModel, { kind: 'confirm' }>; actions: Actions }) {
	const remaining = useCountdown(card.expiresAt);
	const no = useRef<HTMLButtonElement>(null);
	useEffect(() => no.current?.focus({ preventScroll: true }), [card.confirmId]);
	return (
		<>
			<p className="eyebrow">{card.danger ? 'Please check carefully' : 'Needs your yes'}</p>
			<h2 className="card-title">{card.title}</h2>
			{card.details.length > 0 && (
				<dl className="review">
					{card.details.map(([label, value]) => (
						<div key={label} className="review-row">
							<dt>{label}</dt>
							<dd>{value}</dd>
						</div>
					))}
				</dl>
			)}
			<div className="card-actions">
				<button ref={no} className="button primary" onClick={() => actions.confirm(card.confirmId, false)}>
					No
				</button>
				<button className="button" onClick={() => actions.confirm(card.confirmId, true)}>
					Yes
				</button>
			</div>
			<p className="hint">Say “yes” or “no”. {remaining > 0 ? `No answer in ${remaining}s means no.` : 'Not done.'}</p>
		</>
	);
}

function ReadingCard({ card, actions }: { card: Extract<CardModel, { kind: 'reading' }>; actions: Actions }) {
	return (
		<>
			<p className="eyebrow">Reading aloud · {Math.min(card.index + 1, card.total)} of {card.total}</p>
			<h2 className="card-title">{card.title}</h2>
			<div className="card-actions">
				<button className="button" onClick={() => actions.say('previous paragraph')}>Back</button>
				<button className="button primary" onClick={() => actions.say(card.paused ? 'continue reading' : 'pause reading')}>{card.paused ? 'Resume' : 'Pause'}</button>
				<button className="button" onClick={() => actions.say('skip')}>Skip</button>
				<button className="button" onClick={() => actions.say('stop reading')}>Stop</button>
			</div>
			<p className="hint">Or say “pause”, “continue reading”, “skip”, “go back” or “stop reading”.</p>
		</>
	);
}

function ApprovalCard({ card, actions }: { card: Extract<CardModel, { kind: 'approval' }>; actions: Actions }) {
	const [all, setAll] = useState(false);
	const declaration = card.summary.filter(([label]) => label === 'Declaration');
	const rows = card.summary.filter(([label]) => label !== 'Declaration');
	const shown = all ? rows : rows.slice(0, 5);
	const primary = useRef<HTMLButtonElement>(null);
	const remaining = useCountdown(card.expiresAt);
	useEffect(() => primary.current?.focus({ preventScroll: true }), [card.approvalId]);
	return (
		<>
			<p className="eyebrow">Ready to submit</p>
			<h2 className="card-title">Here’s what will be sent</h2>
			<dl className="review">
				{shown.map(([label, value]) => (
					<div key={label} className="review-row">
						<dt>{label.replace(/[:*]\s*$/, '')}</dt>
						<dd>{value}</dd>
					</div>
				))}
			</dl>
			{rows.length > 5 && (
				<button className="link" onClick={() => setAll(!all)} aria-expanded={all}>
					{all ? 'Show fewer' : `Show all ${rows.length}`}
				</button>
			)}
			{declaration.map(([, text]) => (
				<p key={text} className="declaration">
					I’ll also tick: “{text}”
				</p>
			))}
			<div className="card-actions">
				<button ref={primary} className="button primary" onClick={() => actions.approve(card.approvalId, true)}>
					Submit
				</button>
				<button className="button" onClick={() => actions.approve(card.approvalId, false)}>
					Not yet
				</button>
			</div>
			<p className="hint">Say “submit” or “not yet”. {!Number.isFinite(card.expiresAt) ? '' : remaining > 0 ? `Approval is valid for ${remaining}s.` : 'This approval expired.'}</p>
		</>
	);
}

function WorkingCard({ card, busy }: { card: Extract<CardModel, { kind: 'working' }>; busy: string | null }) {
	return (
		<>
			<div className="working-row">
				{busy ? <Wings size={36} label={busy} /> : <Mark size={36} />}
				<div>
					<p className="card-text strong">{card.detail || 'Working'}</p>
					{card.total > 0 && (
						<p className="hint">
							{card.done} of {card.total} fields verified on the page
						</p>
					)}
				</div>
			</div>
			{card.total > 0 && (
				<div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={card.total} aria-valuenow={card.done}>
					<span style={{ transform: `scaleX(${Math.min(1, card.done / Math.max(1, card.total))})` }} />
				</div>
			)}
		</>
	);
}

function ReceiptCard({ card, actions }: { card: Extract<CardModel, { kind: 'receipt' }>; actions: Actions }) {
	return (
		<>
			<p className="eyebrow ok">Submitted · confirmed on the page</p>
			{card.reference ? (
				<h2 className="card-title reference">
					<span className="hint">Reference</span>
					{card.reference}
				</h2>
			) : (
				<h2 className="card-title">{card.outcome}</h2>
			)}
			<div className="card-actions">
				<button className="button" onClick={() => actions.say('read it back')}>Read it back</button>
				<button className="button" onClick={() => actions.say('remember this workflow')}>Remember this</button>
			</div>
		</>
	);
}

function ProblemCard({ card, actions }: { card: Extract<CardModel, { kind: 'problem' }>; actions: Actions }) {
	return (
		<>
			<p className="eyebrow warn">{card.title}</p>
			<p className="card-text strong">{card.message}</p>
			<div className="card-actions">
				{card.actions.includes('continue') && <button className="button primary" onClick={actions.continueTask}>Check again</button>}
				{card.actions.includes('retry') && <button className="button primary" onClick={actions.retry}>Try again</button>}
				{card.actions.includes('open-browser') && <button className="button" onClick={actions.openBrowser}>Open the Yuna browser</button>}
				{card.actions.includes('settings') && <button className="button" onClick={actions.openSettings}>Settings</button>}
			</div>
		</>
	);
}

const SUGGESTIONS = ['Play Pearls by Sade', 'Volume अलि कम गर', 'Find my latest presentation', 'आज Kathmandu को weather कस्तो छ?'];

// The voice stage: Yuna's big glowing waveform (or the glass orb while she thinks), what was heard or said, and an
// "Ask Yuna" pill for typing. Stop is the warm ring, bottom right, whenever something can be stopped.
function VoiceStage({ view, actions }: { view: View; actions: Actions }) {
	const [text, setText] = useState('');
	const input = useRef<HTMLInputElement>(null);
	useEffect(() => {
		if (!view.micOn) input.current?.focus({ preventScroll: true });
	}, []);
	const thinking = view.interaction === 'transcribing' || !!view.busyLabel;
	const speaking = view.interaction === 'speaking';
	const words =
		speaking || view.caption
			? view.caption
			: view.reply || view.transcript || (view.interaction === 'hearing' ? '' : view.micOn ? 'I’m listening…' : 'Say “Hey Yuna”, hold Ctrl+Space, or type below.');
	return (
		<div className="voice-stage">
			<div className="vs-top">
				<span className="vs-name">
					<Sparkle size={9} /> Yuna
				</span>
				<span className="vs-top-right">
					<span className="vs-mode">{view.mode === 'gemini' ? 'Gemini Live' : 'Local voice'}</span>
					<button type="button" className="vs-collapse" onClick={actions.sleep} aria-label="Hide Yuna until you say her name" title="Hide (say “Yuna” to bring me back)">
						{Icon.hide}
					</button>
					<button type="button" className="vs-collapse" onClick={actions.toggleExpand} aria-label="Collapse to the capsule" title="Collapse (Esc)">
						{Icon.chevron}
					</button>
				</span>
			</div>
			<div className="vs-visual">{thinking ? <GlassOrb label={view.busyLabel ?? 'Thinking'} /> : <VoiceWave levels={view.levels} speaking={speaking} />}</div>
			<p key={words} className={`vs-words ${speaking ? 'yuna' : ''}`} lang="mul" aria-live="polite">
				{thinking && view.busyLabel ? `${view.busyLabel}…` : words}
			</p>
			<form
				className="ask-pill"
				onSubmit={(event) => {
					event.preventDefault();
					if (text.trim()) {
						actions.submitText(text.trim());
						setText('');
					}
				}}
			>
				<span className="ask-plus" aria-hidden="true">{Icon.plus}</span>
				<input ref={input} value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask Yuna…" aria-label="Command for Yuna" lang="mul" />
				{text.trim() ? (
					<button type="submit" className="ask-btn send" aria-label="Send">
						{Icon.send}
					</button>
				) : (
					<button type="button" className={`ask-btn ${view.micOn ? 'on' : ''}`} onClick={actions.toggleMic} aria-pressed={view.micOn} aria-label={view.micOn ? 'Stop listening' : 'Listen'}>
						{view.micOn ? <Waveform levels={view.levels.slice(-3)} label="Microphone" /> : Icon.mic}
					</button>
				)}
				{view.canStop && (
					<button type="button" className="stop-ring big" onClick={actions.stop} aria-label="Stop">
						{Icon.stop}
					</button>
				)}
			</form>
			{!view.transcript && !speaking && (
				<ul className="chips" aria-label="Try saying">
					{SUGGESTIONS.map((s) => (
						<li key={s}>
							<button type="button" className="chip" lang="mul" onClick={() => actions.submitText(s)}>
								{s}
							</button>
						</li>
					))}
				</ul>
			)}
		</div>
	);
}

function useCountdown(until: number): number {
	const [now, setNow] = useState(Date.now());
	useEffect(() => {
		const timer = setInterval(() => setNow(Date.now()), 1000);
		return () => clearInterval(timer);
	}, []);
	return Math.max(0, Math.round((until - now) / 1000));
}
