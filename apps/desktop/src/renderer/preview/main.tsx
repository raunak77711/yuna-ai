// Development-only preview of real components in every state. No agent, no model, no microphone: mock data only.
import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Task } from '../../shared/contracts';
import { PREVIEW_STATES, type PreviewState } from '../../shared/previewStates';
import { type Actions, CapsuleView, CardView } from '../components/Capsule';
import { cardForTask, type CardModel, type View } from '../components/view';
import { applyAppearance } from '../lib/appearance';
import '../styles/tokens.css';
import '../styles/capsule.css';
import '../styles/capsule-page.css';
import '../styles/preview.css';

const params = new URLSearchParams(location.search);
const noop = () => undefined;
const actions: Actions = { stop: noop, toggleMic: noop, toggleExpand: noop, hide: noop, sleep: noop, answer: noop, approve: noop, consent: noop, confirm: noop, submitText: noop, continueTask: noop, openBrowser: noop, openSettings: noop, retry: noop, say: noop };

function task(status: Task['status'], extra: Partial<Task> = {}): Task {
	return {
		task_id: 'task_preview',
		kind: 'form_fill',
		goal: 'Fill this using my student profile',
		target_url: 'http://localhost:8088/college/apply',
		revision: 2,
		execution_generation: 2,
		status,
		status_detail: 'Filling Graduation year.',
		fields: {
			a: { field_id: 'a', label: 'First name', kind: 'text', required: true, options: [], observed_value: 'Mira', status: 'verified', step: '', material: true },
			b: { field_id: 'b', label: 'Email', kind: 'email', required: true, options: [], observed_value: 'mira.okafor@example.edu', status: 'verified', step: '', material: true },
			c: { field_id: 'c', label: 'Graduation year', kind: 'select', required: true, options: [], observed_value: '', status: 'pending', step: '', material: false },
			d: { field_id: 'd', label: 'Intended major', kind: 'select', required: true, options: [], observed_value: '', status: 'missing', step: '', material: true },
		},
		blocker: '',
		evidence: [],
		outcome: '',
		...extra,
	} as Task;
}

const summary: Array<[string, string]> = [
	['First name', 'Mira'],
	['Last name', 'Okafor'],
	['Email', 'mira.okafor@example.edu'],
	['Date of birth', '2007-03-14'],
	['Intended major', 'Computer Science'],
	['Intake', 'Spring 2028'],
	['Program level', 'Undergraduate'],
	['Declaration', 'I confirm the information above is accurate'],
];

function scenario(state: PreviewState, tick: number): View {
	const wave = Array.from({ length: 11 }, (_, i) => 0.25 + 0.6 * Math.abs(Math.sin(tick / 3 + i * 0.9))); // mock amplitude (preview only)
	const base: View = { interaction: 'idle', task: null, label: '', levels: Array(11).fill(0), busyLabel: null, card: null, expanded: true, micOn: false, canStop: false, connection: 'connected', mode: 'local', caption: '', captionsOn: true, transcript: '' };
	switch (state) {
		case 'resting':
			return base;
		case 'listening':
			return { ...base, interaction: 'hearing', micOn: true, levels: wave, card: { kind: 'palette' }, transcript: 'YouTube मा Pearls by Sade बजाऊ न' };
		case 'thinking':
			return { ...base, interaction: 'transcribing', micOn: true, card: { kind: 'palette' }, transcript: 'Volume अलि कम गर न' };
		case 'working': {
			const t = task('running');
			return { ...base, task: t, card: cardForTask(t), busyLabel: 'Waiting for the next page', canStop: true };
		}
		case 'speaking':
			return { ...base, interaction: 'speaking', micOn: true, canStop: true, levels: wave, card: { kind: 'palette' }, caption: 'Playing Sade – Pearls. मज्जा लिनुहोस् ✦' };
		case 'question': {
			const t = task('needs_input', { question: { question_id: 'q1', field_id: 'd', prompt: 'What should I choose for Intended major? Computer Science, Business Administration, Biology, Mechanical Engineering, Psychology, or Economics.', choices: ['Computer Science', 'Business Administration', 'Biology', 'Mechanical Engineering', 'Psychology', 'Economics'], task_revision: 1 } });
			return { ...base, task: t, card: cardForTask(t), micOn: true, canStop: true, levels: wave.map((v) => v * 0.3) };
		}
		case 'correction':
			return { ...base, task: task('running', { status_detail: 'Changing Intake to Spring 2028.' }), canStop: true, expanded: false, caption: 'Done. Intake is now Spring 2028.' };
		case 'approval': {
			const t = task('needs_approval', { approval: { approval_id: 'apr1', task_revision: 2, summary, expires_at: Date.now() + 118000, state: 'pending' } });
			return { ...base, task: t, card: cardForTask(t), micOn: true, canStop: true };
		}
		case 'receipt': {
			const t = task('completed', { outcome: 'Submitted. Reference HC-2026-18602.', evidence: ['receipt:HC-2026-18602', 'url:http://localhost:8088/college/apply'] });
			return { ...base, task: t, card: cardForTask(t) };
		}
		case 'error-offline':
			return { ...base, connection: 'offline', card: { kind: 'problem', title: 'Offline', message: "I couldn't connect. Your form is still open.", actions: ['retry', 'settings'] } as CardModel };
		case 'palette':
			return { ...base, micOn: true, card: { kind: 'palette' }, levels: wave.map((v) => v * 0.15), interaction: 'listening' };
		case 'paused': {
			const t = task('paused', { status_detail: 'Paused. Say continue when you’re ready.' });
			return { ...base, task: t, card: cardForTask(t), canStop: true };
		}
	}
}

function Stage({ state, tick }: { state: PreviewState; tick: number }) {
	const view = scenario(state, tick);
	return (
		<div className="stage preview-stage" data-edge="bottom">
			{view.caption && !(view.expanded && view.card) && <div className="caption">{view.caption}</div>}
			{view.expanded && view.card && <CardView card={view.card} view={view} actions={actions} />}
			<CapsuleView view={view} actions={actions} />
		</div>
	);
}

function Preview() {
	const [tick, setTick] = useState(0);
	const [theme, setTheme] = useState<'light' | 'dark'>((params.get('theme') as 'light' | 'dark') || 'light');
	const [reduced, setReduced] = useState(false);
	const [scale, setScale] = useState(1);
	const single = params.get('state') as PreviewState | null;
	useEffect(() => {
		const timer = setInterval(() => setTick((t) => t + 1), 90);
		return () => clearInterval(timer);
	}, []);
	useEffect(() => applyAppearance({ theme, reducedMotion: reduced ? 'on' : 'system', highContrast: false, textScale: scale }), [theme, reduced, scale]);
	useEffect(() => {
		document.body.dataset.surface = theme;
	}, [theme]);

	if (single) {
		return (
			<div className="capture">
				<div className="preview-badge">Preview · mock data · not live</div>
				<Stage state={single} tick={params.get('capture') ? 7 : tick} />
			</div>
		);
	}
	return (
		<main className="gallery">
			<header className="gallery-head">
				<div>
					<h1>Yuna component preview</h1>
					<p>Real components with mock data. Nothing here talks to the agent, Gemini or the microphone.</p>
				</div>
				<div className="gallery-controls">
					<button onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>Theme: {theme}</button>
					<button onClick={() => setReduced(!reduced)} aria-pressed={reduced}>Reduced motion: {reduced ? 'on' : 'off'}</button>
					<button onClick={() => setScale(scale === 1 ? 1.3 : 1)}>Text {scale === 1 ? '100%' : '130%'}</button>
				</div>
			</header>
			<div className="grid">
				{PREVIEW_STATES.map((state) => (
					<figure key={state} className="tile">
						<Stage state={state} tick={tick} />
						<figcaption>{state}</figcaption>
					</figure>
				))}
			</div>
		</main>
	);
}

createRoot(document.getElementById('root')!).render(<Preview />);
