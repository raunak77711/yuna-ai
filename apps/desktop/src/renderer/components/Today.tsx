// What's on today: running timers and focus, tasks to tick off, habits with the last seven days. The widget and the home
// window show the same thing; everything here can also be done by voice.
import { useEffect, useState } from 'react';
import type { Today, TodayTask } from '../../shared/contracts';

export type TodayAct = (op: string, id?: string, text?: string) => void;

export function clock(seconds: number): string {
	const left = Math.max(0, Math.ceil(seconds));
	const h = Math.floor(left / 3600);
	const m = Math.floor((left % 3600) / 60);
	const s = String(left % 60).padStart(2, '0');
	return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

export function dueLabel(task: Pick<TodayTask, 'due' | 'all_day'>, now: Date): { text: string; late: boolean } | null {
	if (!task.due) return null;
	const due = new Date(task.due * 1000);
	const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	const away = Math.round((day(due) - day(now)) / 86_400_000);
	const at = due.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
	if (away < 0) return { text: away === -1 ? 'Yesterday' : `${-away} days late`, late: true };
	if (away === 0) return { text: task.all_day ? 'Today' : at, late: !task.all_day && due < now };
	if (away === 1) return { text: task.all_day ? 'Tomorrow' : `Tomorrow ${at}`, late: false };
	return { text: due.toLocaleDateString([], away < 7 ? { weekday: 'long' } : { day: 'numeric', month: 'short' }), late: false };
}

/** The current second, only while something is counting down: an idle widget does no work at all. */
function useNow(running: boolean): number {
	const [now, setNow] = useState(() => Date.now() / 1000);
	useEffect(() => {
		setNow(Date.now() / 1000);
		const every = setInterval(() => setNow(Date.now() / 1000), running ? 1000 : 60_000);
		return () => clearInterval(every);
	}, [running]);
	return now;
}

const capital = (text: string) => text[0].toUpperCase() + text.slice(1);
const Tick = () => <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.8 8.4l2.8 2.8 5.6-6.4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" /></svg>;
const Cross = () => <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>;

function Countdown({ name, ends, total, now, stop, label }: { name: string; ends: number; total: number; now: number; stop: () => void; label: string }) {
	const left = Math.max(0, ends - now);
	return (
		<li className="td-count">
			<span className="td-count-time" role="timer" aria-label={`${name}: ${clock(left)} left`}>{clock(left)}</span>
			<span className="td-count-name">{name}</span>
			<button className="td-x" onClick={stop} aria-label={label} title={label}><Cross /></button>
			<span className="td-track" aria-hidden="true"><span style={{ transform: `scaleX(${total ? Math.min(1, left / total) : 0})` }} /></span>
		</li>
	);
}

export function TodayView({ today, act, limit = 6 }: { today: Today; act: TodayAct; limit?: number }) {
	const now = useNow(!!today.focus || today.timers.length > 0);
	const date = new Date(now * 1000);
	const { tasks, habits, done_today: done } = today;
	const nothing = !today.focus && !today.timers.length && !tasks.length && !habits.length && !done.length;
	return (
		<div className="td">
			{(today.focus || today.timers.length > 0) && (
				<ul className="td-counts" aria-label="Running now">
					{today.focus && <Countdown name={capital(today.focus.on || 'focus')} ends={today.focus.ends} total={today.focus.total} now={now} stop={() => act('end_focus')} label="End focus" />}
					{today.timers.map((t) => (
						<Countdown key={t.id} name={capital(t.name || 'timer')} ends={t.ends} total={t.total} now={now} stop={() => act('cancel_timer', t.id)} label={`Cancel ${t.name || 'the'} timer`} />
					))}
				</ul>
			)}
			{(tasks.length > 0 || done.length > 0) && (
				<ul className="td-tasks" aria-label="Tasks">
					{tasks.slice(0, limit).map((t) => {
						const due = dueLabel(t, date);
						return (
							<li key={t.id}>
								<button className="td-task" role="checkbox" aria-checked={false} data-priority={t.priority} onClick={() => act('done', t.id)}>
									<span className="td-box" aria-hidden="true"><Tick /></span>
									<span className="td-title">{t.title}</span>
									{t.priority === 'high' && <span className="sr-only">high priority</span>}
									{due && <span className={`td-due${due.late ? ' late' : ''}`}>{due.text}</span>}
								</button>
							</li>
						);
					})}
					{done.slice(-2).map((t) => (
						<li key={t.id}>
							<button className="td-task" role="checkbox" aria-checked onClick={() => act('undo', t.id)} title="Not done after all">
								<span className="td-box" aria-hidden="true"><Tick /></span>
								<span className="td-title">{t.title}</span>
							</button>
						</li>
					))}
				</ul>
			)}
			{tasks.length > limit && <p className="td-more">{tasks.length - limit} more. Ask “what are my tasks?”</p>}
			{habits.length > 0 && (
				<ul className="td-habits" aria-label="Habits">
					{habits.map((h) => (
						<li key={h.id}>
							<button className="td-habit" role="checkbox" aria-checked={h.done} onClick={() => act(h.done ? 'undo' : 'done', h.id)}>
								<span className="td-title">{h.name}</span>
								<span className="td-week" aria-hidden="true">{h.week.map((on, i) => <i key={i} data-on={on} data-today={i === 6} />)}</span>
								<span className="td-streak">{h.streak}<span className="sr-only"> days in a row</span></span>
							</button>
						</li>
					))}
				</ul>
			)}
			{nothing && <p className="td-empty">Nothing on today. Say “add a task” or “set a timer for ten minutes”.</p>}
		</div>
	);
}
