// Timers, focus, tasks and habits; where music plays; how much Yuna asks; saved sign-ins. All of it also works by voice.
import { useEffect, useRef, useState } from 'react';
import type { Today } from '../../../shared/contracts';
import { TodayView } from '../../components/Today';
import '../../styles/today.css';
import { api, type Options, type SavedAccount, yuna } from '../service';
import { useYuna } from '../store';
import { Confirm, Group, Row, Segmented, Toggle } from './controls';

function Add({ label, placeholder, onAdd }: { label: string; placeholder: string; onAdd: (text: string) => Promise<unknown> }) {
	const [text, setText] = useState('');
	return (
		<form
			className="s-add"
			onSubmit={(event) => {
				event.preventDefault();
				if (text.trim()) void onAdd(text.trim()).then(() => setText(''));
			}}
		>
			<input className="s-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} aria-label={label} maxLength={200} />
			<button className="h-btn is-small" disabled={!text.trim()}>
				{label}
			</button>
		</form>
	);
}

export function TodayPanel() {
	const { settings, update } = useYuna();
	const [today, setToday] = useState<Today | null | undefined>(undefined);
	const [options, setOptions] = useState<Options | null>(null);
	const [removing, setRemoving] = useState('');
	useEffect(() => {
		void yuna.today().then((t) => setToday(t ?? null));
		void api.options().then(setOptions);
		return yuna.on.today(setToday);
	}, []);
	const act = (op: string, id = '', text = '') => api.organizer(op, id, text);
	if (today === undefined) return <p className="s-row-hint">Getting your day…</p>;
	if (today === null) return <p className="s-row-why">Yuna’s service isn’t reachable, so your tasks can’t be shown. The startup bar at the top says what’s wrong.</p>;
	return (
		<>
			<Group>
				<div className="s-today">
					<TodayView today={today} act={(op, id, text) => void act(op, id, text)} limit={30} />
				</div>
			</Group>
			<Group title="Add" note="Say it or write it the way you would tell someone: “physics homework tomorrow at 5, high priority”, “pay rent every month on the 1st”.">
				<Row id="task-add" label="Task">
					<Add label="Add task" placeholder="Call the bank on Friday" onAdd={(text) => act('add_task', '', text)} />
				</Row>
				<Row id="habit-add" label="Daily habit">
					<Add label="Add habit" placeholder="Reading" onAdd={(text) => act('add_habit', '', text)} />
				</Row>
				<Row id="focus-start" label="Focus mode" hint="25 minutes. Chat, video and social apps are put away once; opening one again brings it back.">
					<button className="h-btn is-small" onClick={() => void act(today.focus ? 'end_focus' : 'focus')}>
						{today.focus ? 'End focus' : 'Start focus'}
					</button>
				</Row>
			</Group>
			<Group title="Widget">
				<Row id="widget" label="Show it on the desktop" hint="A small card with the same list. Drag it by its top; it stays where you put it.">
					<Toggle label="Show the today widget" checked={settings.widgetShown} onChange={(v) => void update({ widgetShown: v })} />
				</Row>
				<Row id="widget-top" label="Keep it in front of other windows">
					<Toggle label="Keep the widget in front" checked={settings.widgetOnTop} onChange={(v) => void update({ widgetOnTop: v })} />
				</Row>
			</Group>
			{options && (
				<Group title="Music">
					<Row id="music-app" label="Play songs in" hint="Say “on Spotify” or “on YouTube” to pick the other one for a song.">
						<Segmented id="music-app" label="Play songs in" value={options.music_app} onChange={(music_app) => void api.setOptions({ music_app }).then((o) => o && setOptions(o))} options={[['spotify', 'Spotify'], ['youtube', 'YouTube']]} />
					</Row>
				</Group>
			)}
			{(today.habits.length > 0 || today.tasks.length > 0) && (
				<Group title="Remove" note="A removed habit loses its history. A removed task can come back: say “bring that task back”.">
					{today.tasks.map((t) => (
						<Row key={t.id} id={`rm-${t.id}`} label={t.title}>
							<button className="h-btn is-small is-ghost" onClick={() => void act('delete_task', t.id)} aria-label={`Remove task ${t.title}`}>
								Remove
							</button>
						</Row>
					))}
					{today.habits.map((h) => (
						<Row key={h.id} id={`rm-${h.id}`} label={h.name} hint={`Habit, ${h.streak} ${h.streak === 1 ? 'day' : 'days'} in a row`}>
							<Confirm label="Remove" confirmLabel={`Remove ${h.name}?`} armed={removing === h.id} setArmed={(v) => setRemoving(v ? h.id : '')} onConfirm={() => void act('remove_habit', h.id)} />
						</Row>
					))}
				</Group>
			)}
		</>
	);
}

/** Standard, trusted or hands-free: what Yuna stops asking about. Sending, buying and the like always ask. */
export function AskingMode() {
	const [options, setOptions] = useState<Options | null>(null);
	useEffect(() => void api.options().then(setOptions), []);
	if (!options) return null;
	return (
		<Group title="How much Yuna asks" note="Whatever you choose, Yuna always asks before she sends, posts, buys or uploads anything.">
			<Row id="perm-mode" label="Mode" hint={options.profiles[options.permission_profile]}>
				<Segmented id="perm-mode" label="How much Yuna asks" value={options.permission_profile} onChange={(permission_profile) => void api.setOptions({ permission_profile }).then((o) => o && setOptions(o))} options={[['standard', 'Standard'], ['trusted', 'Trusted'], ['hands-free', 'Hands-free']]} />
			</Row>
		</Group>
	);
}

/** Saved sign-ins: names only. The passwords are in Windows Credential Manager and never pass through here. */
export function SignIns() {
	const [accounts, setAccounts] = useState<SavedAccount[]>([]);
	const [armed, setArmed] = useState('');
	const alive = useRef(true);
	const load = () => void api.accounts().then((list) => alive.current && setAccounts(list));
	useEffect(() => {
		alive.current = true;
		load();
		return () => void (alive.current = false);
	}, []);
	return (
		<Group title="Saved sign-ins" note="Windows asks for the password and keeps it in Credential Manager. Yuna puts it straight into the website’s password box; no AI ever sees it. Codes and security checks stay yours to do.">
			{accounts.map((a) => (
				<Row key={`${a.site} ${a.account}`} id={`account-${a.site}`} label={a.site} hint={a.account}>
					<Confirm label="Forget" confirmLabel={`Forget ${a.account}?`} armed={armed === a.site + a.account} setArmed={(v) => setArmed(v ? a.site + a.account : '')} onConfirm={() => void api.forgetAccount(a).then(load)} />
				</Row>
			))}
			<Row id="sign-ins" label={accounts.length ? 'Another website' : 'No sign-ins saved yet'}>
				<Add label="Save sign-in" placeholder="example.com" onAdd={(site) => api.addAccount(site).then(load)} />
			</Row>
		</Group>
	);
}
