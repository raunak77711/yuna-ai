// One live picture of Yuna for the whole home window: settings, connection status, the floating assistant's state and
// the agent's current task. All of it comes from the main process; nothing here is simulated.
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { AgentEvent, AssistantState, Settings, Status, Task } from '../../shared/contracts';
import { defaultSettings, idleAssistant } from '../../shared/contracts';
import { applyAppearance } from '../lib/appearance';
import { offlineStatus, yuna } from './service';

export type Phase = 'offline' | 'resting' | 'listening' | 'hearing' | 'thinking' | 'working' | 'speaking' | 'question' | 'approval' | 'done' | 'problem';

export interface LogEntry {
	id: string;
	at: number;
	kind: 'you' | 'yuna' | 'progress' | 'error' | 'step' | 'notice';
	text: string;
}

interface YunaContext {
	settings: Settings;
	status: Status;
	assistant: AssistantState;
	task: Task | null;
	phase: Phase;
	log: LogEntry[];
	levels: React.MutableRefObject<number[]>; // real waveform levels, ~30/s while this window is visible (no re-renders)
	activatedAt: number; // last time the real assistant was summoned (shortcut, wake phrase, tray or here)
	update: (patch: Partial<Settings>) => Promise<Settings>;
}

const Ctx = createContext<YunaContext | null>(null);

export function useYuna(): YunaContext {
	const value = useContext(Ctx);
	if (!value) throw new Error('useYuna outside YunaProvider');
	return value;
}

export function phaseOf(status: Status, assistant: AssistantState, task: Task | null): Phase {
	if (status.connection !== 'connected') return 'offline';
	if (task?.status === 'needs_approval') return 'approval';
	if (task?.status === 'needs_input') return 'question';
	if (assistant.interaction === 'speaking') return 'speaking';
	if (assistant.interaction === 'hearing') return 'hearing';
	if (assistant.interaction === 'transcribing') return 'thinking';
	if (assistant.busyLabel || task?.status === 'running') return 'working';
	if (task && ['blocked', 'failed', 'outcome_unknown'].includes(task.status)) return 'problem';
	if (assistant.interaction === 'listening' || assistant.micOn) return 'listening';
	return 'resting';
}

export const PHASE_LABEL: Record<Phase, string> = {
	offline: 'Not connected',
	resting: 'Resting',
	listening: 'Listening',
	hearing: 'Hearing you',
	thinking: 'Thinking',
	working: 'Working',
	speaking: 'Speaking',
	question: 'Needs your answer',
	approval: 'Waiting for approval',
	done: 'Done',
	problem: 'Needs a hand',
};

let seq = 0;
const entry = (kind: LogEntry['kind'], text: string): LogEntry => ({ id: `l${++seq}`, at: Date.now(), kind, text });

export function YunaProvider({ children }: { children: ReactNode }) {
	const [settings, setSettings] = useState<Settings>({ ...defaultSettings });
	const [status, setStatus] = useState<Status>(yuna.connected ? { ...offlineStatus, connection: 'connecting', agentDetail: '' } : offlineStatus);
	const [assistant, setAssistant] = useState<AssistantState>(idleAssistant);
	const [task, setTask] = useState<Task | null>(null);
	const [log, setLog] = useState<LogEntry[]>([]);
	const [activatedAt, setActivatedAt] = useState(0);
	const levels = useRef<number[]>(Array(11).fill(0));
	const busy = useRef(new Map<string, string>());

	useEffect(() => {
		const push = (item: LogEntry) => setLog((previous) => [...previous.slice(-59), item]);
		const applySettings = (next: Settings) => {
			setSettings(next);
			applyAppearance(next);
		};
		void yuna.getSettings().then(applySettings);
		void yuna.getStatus().then(setStatus);
		void yuna.getAssistant().then(({ state, task: current }) => {
			setAssistant(state);
			setTask(current);
		});
		const offs = [
			yuna.on.settings(applySettings),
			yuna.on.status(setStatus),
			yuna.on.assistant(setAssistant),
			yuna.on.levels((next) => (levels.current = next)),
			yuna.on.activated(() => setActivatedAt(Date.now())),
			yuna.on.event((event: AgentEvent) => {
				const p = event.payload as Record<string, any>;
				switch (event.event_type) {
					case 'task_updated':
						setTask((p.task as Task) ?? null);
						break;
					case 'say':
						push(entry(p.kind === 'error' ? 'error' : p.kind === 'progress' ? 'progress' : 'yuna', String(p.text ?? '')));
						break;
					case 'transcript':
						if (p.role === 'user' && p.final !== false && p.text) push(entry('you', String(p.text)));
						break;
					case 'busy':
						if (p.active && !busy.current.has(p.id)) push(entry('step', String(p.label ?? 'Working')));
						if (p.active) busy.current.set(p.id, p.label);
						else busy.current.delete(p.id);
						break;
					case 'notice':
						if (p.kind === 'workflow_saved') push(entry('notice', `Saved workflow “${p.name}”`));
						break;
				}
			}),
		];
		return () => offs.forEach((off) => off());
	}, []);

	// When the window stops being visible, the waveform must fall back to silence rather than freeze mid-word.
	useEffect(() => {
		if (assistant.interaction === 'idle' && !assistant.micOn) levels.current = Array(11).fill(0);
	}, [assistant.interaction, assistant.micOn]);

	const value = useMemo<YunaContext>(
		() => ({
			settings,
			status,
			assistant,
			task,
			phase: phaseOf(status, assistant, task),
			log,
			levels,
			activatedAt,
			update: async (patch) => {
				const next = await yuna.setSettings(patch);
				setSettings(next);
				applyAppearance(next);
				return next;
			},
		}),
		[settings, status, assistant, task, log, activatedAt],
	);
	return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
