import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Settings, Status } from '../../shared/contracts';
import { Mark, Sparkle } from '../components/Brand';
import { applyAppearance } from '../lib/appearance';
import { AudioManager } from '../lib/audio';
import { englishVoices } from '../lib/speech';
import '../styles/tokens.css';
import '../styles/settings.css';

const yuna = (window as any).yuna;
const GLYPH: Record<string, string> = { welcome: '✦', general: '◎', voice: '♪', browser: '◫', profile: '☺', memory: '♡', workflows: '↻', activity: '≡', appearance: '◐', diagnostics: '⚙', about: 'ⓘ' };

function Face({ size = 46 }: { size?: number }) {
	return (
		<span className="brand-face" style={{ width: size, height: size }}>
			<Mark size={size} />
			<Sparkle size={Math.round(size * 0.26)} />
		</span>
	);
}

// The pill slider from the reference ("Volume • • • | • • • 54"): a real range input layered on top keeps it accessible.
function PillSlider({ label, min, max, step, value, onChange, format }: { label: string; min: number; max: number; step: number; value: number; onChange: (v: number) => void; format: (v: number) => string }) {
	const fraction = (value - min) / (max - min);
	return (
		<span className="pill-slider">
			<span className="ps-fill" style={{ width: `calc(42px + (100% - 42px) * ${fraction})` }} />
			<span className="ps-dots">{Array.from({ length: 6 }, (_, i) => <i key={i} />)}</span>
			<span className="ps-label">{label}</span>
			<span className="ps-value">{format(value)}</span>
			<input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label={label} aria-valuetext={format(value)} />
		</span>
	);
}

const TABS = [
	['welcome', 'Welcome'],
	['general', 'General'],
	['voice', 'Voice & wake phrase'],
	['browser', 'Browser & permissions'],
	['profile', 'Profile'],
	['memory', 'Memory'],
	['workflows', 'Workflows'],
	['activity', 'Activity'],
	['appearance', 'Appearance & access'],
	['diagnostics', 'Diagnostics'],
	['about', 'About & credits'],
] as const;
type Tab = (typeof TABS)[number][0];

function App() {
	const [tab, setTab] = useState<Tab>(((location.hash.slice(1) as Tab) || 'general'));
	const [settings, setSettings] = useState<Settings | null>(null);
	const [status, setStatus] = useState<Status | null>(null);
	useEffect(() => {
		void yuna.getSettings().then((s: Settings) => (setSettings(s), applyAppearance(s)));
		void yuna.getStatus().then(setStatus);
		const offs = [yuna.on.settings((s: Settings) => (setSettings(s), applyAppearance(s))), yuna.on.status(setStatus), yuna.on.settingsTab((t: Tab) => setTab(t))];
		return () => offs.forEach((off: () => void) => off());
	}, []);
	const update = (patch: Partial<Settings>) => yuna.setSettings(patch).then(setSettings);
	if (!settings) return null;
	return (
		<div className="layout">
			<nav className="nav" aria-label="Settings sections">
				<div className="brand">
					<Face />
					<div>
						<div className="brand-name">Yuna</div>
						<div className="brand-status">
							<span className={`dot ${status?.connection === 'connected' ? 'on' : 'warn'}`} />
							{status?.connection === 'connected' ? (status.mode === 'gemini' ? 'Here with Gemini' : 'Here, local mode') : 'Waking up…'}
						</div>
					</div>
				</div>
				{TABS.map(([id, label]) => (
					<button key={id} className={`nav-item ${tab === id ? 'active' : ''}`} aria-current={tab === id ? 'page' : undefined} onClick={() => setTab(id)}>
						<span className="nav-ico" aria-hidden="true">{GLYPH[id]}</span>
						{label}
					</button>
				))}
			</nav>
			<main className="content" tabIndex={-1}>
				{tab === 'welcome' && <Welcome settings={settings} status={status} update={update} />}
				{tab === 'general' && <General settings={settings} status={status} update={update} />}
				{tab === 'voice' && <Voice settings={settings} update={update} />}
				{tab === 'browser' && <Browser status={status} />}
				{tab === 'profile' && <Profile />}
				{tab === 'memory' && <Memory />}
				{tab === 'workflows' && <Workflows />}
				{tab === 'activity' && <Activity />}
				{tab === 'appearance' && <Appearance settings={settings} update={update} />}
				{tab === 'diagnostics' && <Diagnostics />}
				{tab === 'about' && <About />}
			</main>
		</div>
	);
}

type SectionProps = { settings: Settings; update: (patch: Partial<Settings>) => void };

function Welcome({ settings, status, update }: SectionProps & { status: Status | null }) {
	return (
		<section>
			<div className="hero">
				<Face size={84} />
				<div>
					<h1>Hi, I’m Yuna ✦</h1>
					<p>Talk to me in English, नेपाली, or both. Tap <kbd>Ctrl</kbd>+<kbd>Space</kbd> to call me, or hold it and speak. Say “Hey Yuna” when wake is on.</p>
				</div>
			</div>
			<p className="lede">Your intention is the interface. Say what you want; Yuna opens apps, plays music, types for you and fills forms, asks only what’s missing, and shows you that it worked.</p>
			<h2>How your information is handled</h2>
			<ul className="plain">
				<li>
					<strong>Gemini (cloud), when connected.</strong> Conversation, reasoning and voice go to Google’s Gemini API through the Yuna service on this computer. It is{' '}
					{status?.mode === 'gemini' ? (
						<>
							<strong>connected</strong>, so Gemini handles conversation and Yuna’s voice.
						</>
					) : (
						<>
							<strong>not connected yet</strong>, so Yuna runs in <em>local mode</em>.
						</>
					)}
				</li>
				<li>
					<strong>Local speech (this computer).</strong> In local mode your voice is transcribed on this machine by Whisper. Local transcription doesn’t make websites or Gemini work offline.
				</li>
				<li>
					<strong>“Hey Yuna” is off by default.</strong> If you turn it on, the microphone listens on this computer only, the tray shows it, and nothing is sent anywhere until you say the phrase.
				</li>
				<li>
					<strong>Forms.</strong> Yuna types only approved profile facts, only on the site you started on, and never submits without your explicit OK for those exact details.
				</li>
			</ul>
			<h2>Get set up</h2>
			<ol className="plain">
				<li>
					Shortcut: tap <kbd>{status?.hotkey.accelerator?.replace('Control', 'Ctrl') || settings.hotkey}</kbd> to show or hide Yuna; hold it, speak, and let go for push-to-talk (into the app you’re in when a text box is focused). While Yuna runs it takes this shortcut everywhere, including code-completion in some editors; you can change it in General.
					{status?.hotkey.detail && <span className="warning"> {status.hotkey.detail}</span>}
				</li>
				<li>
					Microphone: try it in <a href="#voice" onClick={() => (location.hash = 'voice')}>Voice</a>.
				</li>
				<li>
					Browser: Yuna works in its own browser profile, separate from your personal one. <button className="inline" onClick={() => yuna.openBrowser()}>Open the Yuna browser</button>
				</li>
			</ol>
			<button className="primary" onClick={() => update({ onboarded: true })} disabled={settings.onboarded}>
				{settings.onboarded ? 'All set' : 'Got it'}
			</button>
		</section>
	);
}

function General({ settings, status, update }: SectionProps & { status: Status | null }) {
	const [recording, setRecording] = useState(false);
	useEffect(() => {
		if (!recording) return;
		const onKey = (event: KeyboardEvent) => {
			event.preventDefault();
			if (['Control', 'Shift', 'Alt', 'Meta'].includes(event.key)) return;
			const parts = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.shiftKey && 'Shift'].filter(Boolean) as string[];
			if (!parts.length) return;
			update({ hotkey: [...parts, event.key.length === 1 ? event.key.toUpperCase() : event.key].join('+') });
			setRecording(false);
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	}, [recording]);
	return (
		<section>
			<h1>General</h1>
			<Row label="Shortcut" hint={status?.hotkey.registered ? `Active: ${status.hotkey.accelerator}` : 'Not registered'}>
				<button onClick={() => setRecording(true)} aria-live="polite">
					{recording ? 'Press the new shortcut…' : settings.hotkey.replace('Control', 'Ctrl')}
				</button>
			</Row>
			{status?.hotkey.detail && <p className="warning">{status.hotkey.detail}</p>}
			<Row label="Start listening when opened" hint="Off: the shortcut opens a typed command box only.">
				<Toggle checked={settings.listenOnActivate} onChange={(v) => update({ listenOnActivate: v })} />
			</Row>
			<Row label="Where Yuna appears">
				<select value={settings.edge} onChange={(e) => update({ edge: e.target.value as Settings['edge'] })}>
					<option value="bottom">Bottom of the screen</option>
					<option value="top">Top</option>
					<option value="left">Left</option>
					<option value="right">Right</option>
				</select>
			</Row>
		</section>
	);
}

function Voice({ settings, update }: SectionProps) {
	const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
	const [level, setLevel] = useState(0);
	const [testing, setTesting] = useState(false);
	const [calibration, setCalibration] = useState<string[]>([]);
	const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
	const manager = useRef<AudioManager | null>(null);
	useEffect(() => {
		void navigator.mediaDevices.enumerateDevices().then((all) => setDevices(all.filter((d) => d.kind === 'audioinput')));
		const load = () => setVoices(englishVoices());
		load();
		speechSynthesis.onvoiceschanged = load;
		return () => void manager.current?.close();
	}, []);
	async function test() {
		if (testing) {
			await manager.current?.close();
			setTesting(false);
			setLevel(0);
			return;
		}
		// An explicit, temporary test: the meter and the "Hey Yuna" check. Closed as soon as you stop.
		manager.current = new AudioManager({
			level: (rms) => setLevel(Math.min(1, Math.sqrt(rms) * 3.2)),
			speechStart: () => undefined,
			utterance: async (wav) => {
				const result = await yuna.voice('wake-test', wav);
				setCalibration((c) => [...c.slice(-4), result?.wake ? '✓ heard “Hey Yuna”' : '✗ not recognised as the wake phrase']);
			},
			liveChunk: () => undefined,
			error: (message) => setCalibration((c) => [...c, message]),
		});
		manager.current.sensitivity = settings.wakeSensitivity;
		await manager.current.open(settings.micDeviceId);
		manager.current.setRoute('wake');
		setTesting(true);
	}
	return (
		<section>
			<h1>Voice & wake phrase</h1>
			<Row label="Microphone">
				<select value={settings.micDeviceId} onChange={(e) => update({ micDeviceId: e.target.value })}>
					<option value="default">System default</option>
					{devices.filter((d) => d.deviceId !== 'default').map((d) => (
						<option key={d.deviceId} value={d.deviceId}>
							{d.label || 'Microphone'}
						</option>
					))}
				</select>
			</Row>
			<Row label="Test & calibrate" hint="Say “Hey Yuna” a few times. Checked on this computer only.">
				<button onClick={test}>{testing ? 'Stop test' : 'Start test'}</button>
			</Row>
			<div className="meter" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
				<span style={{ transform: `scaleX(${level})` }} />
			</div>
			{calibration.length > 0 && <ul className="plain small" aria-live="polite">{calibration.map((line, i) => <li key={i}>{line}</li>)}</ul>}
			<Row label="Listen for “Hey Yuna” / “Eh Yuna”" hint="Off by default. Local only; the tray shows when it’s on.">
				<Toggle checked={settings.ambientWake} onChange={(v) => update({ ambientWake: v })} />
			</Row>
			<Row label="Also wake on just “Yuna”" hint="May trigger more often by accident.">
				<Toggle checked={settings.allowBareYuna} onChange={(v) => update({ allowBareYuna: v })} />
			</Row>
			<Row label="Sensitivity" hint="Higher hears quieter speech, but also more background noise.">
				<PillSlider label="Sensitivity" min={0} max={1} step={0.05} value={settings.wakeSensitivity} onChange={(v) => update({ wakeSensitivity: v })} format={(v) => `${Math.round(v * 100)}`} />
			</Row>
			<h2>Yuna’s voice</h2>
			<Row label="Spoken replies" hint="Screen reader only: Yuna stays quiet and your screen reader announces instead, so two voices never overlap.">
				<select value={settings.speech} onChange={(e) => update({ speech: e.target.value as Settings['speech'] })}>
					<option value="voice">Yuna speaks</option>
					<option value="screen-reader">Screen reader only</option>
					<option value="off">Text only</option>
				</select>
			</Row>
			<Row label="Voice">
				<select value={settings.voiceName} onChange={(e) => update({ voiceName: e.target.value })}>
					<option value="">Automatic</option>
					{voices.map((v) => (
						<option key={v.name} value={v.name}>{v.name}</option>
					))}
				</select>
			</Row>
			<Row label="Speaking rate">
				<PillSlider label="Rate" min={0.7} max={1.5} step={0.05} value={settings.speechRate} onChange={(v) => update({ speechRate: v })} format={(v) => `${v.toFixed(2)}×`} />
			</Row>
			<Row label="Captions">
				<Toggle checked={settings.captions} onChange={(v) => update({ captions: v })} />
			</Row>
			<Row label="Soft sounds" hint="Short tones for open, question and done.">
				<Toggle checked={settings.sounds} onChange={(v) => update({ sounds: v })} />
			</Row>
			<Row label="Volume">
				<PillSlider label="Volume" min={0} max={1} step={0.05} value={settings.volume} onChange={(v) => update({ volume: v })} format={(v) => `${Math.round(v * 100)}`} />
			</Row>
			<Row label="Voice engine" hint="Gemini Live needs a Gemini key on the Yuna service. Local uses Whisper on this computer.">
				<select value={settings.voiceMode} onChange={(e) => update({ voiceMode: e.target.value as Settings['voiceMode'] })}>
					<option value="auto">Automatic</option>
					<option value="gemini-live">Gemini Live</option>
					<option value="local-whisper">Local (Whisper)</option>
				</select>
			</Row>
			<Row label="Yuna’s voice (Gemini Live)" hint="Used from the next conversation. Every voice speaks English and Nepali.">
				<select value={settings.liveVoice} onChange={(e) => update({ liveVoice: e.target.value })} aria-label="Yuna's voice">
					{LIVE_VOICES.map(([name, tone]) => (
						<option key={name} value={name}>
							{name} — {tone}
						</option>
					))}
				</select>
			</Row>
			<h2>Push-to-talk dictation</h2>
			<Row label="Type exactly what I say" hint="Off: Yuna removes fillers and fixes punctuation, keeping your words and language. On: verbatim.">
				<Toggle checked={settings.verbatimDictation} onChange={(v) => update({ verbatimDictation: v })} />
			</Row>
			<Row label="Hold time for push-to-talk" hint="Holding the shortcut longer than this starts push-to-talk; a quicker tap shows or hides Yuna.">
				<select value={settings.holdToTalkMs} onChange={(e) => update({ holdToTalkMs: Number(e.target.value) })} aria-label="Hold time">
					{[200, 250, 350, 500].map((ms) => (
						<option key={ms} value={ms}>
							{ms} ms
						</option>
					))}
				</select>
			</Row>
			<Row label="Voice only (no capsule)" hint="Yuna listens, speaks and acts without showing anything on screen. The tray icon still shows the microphone state.">
				<Toggle checked={settings.invisible} onChange={(v) => update({ invisible: v })} />
			</Row>
		</section>
	);
}

function Browser({ status }: { status: Status | null }) {
	const [diagnostics, setDiagnostics] = useState<any>(null);
	useEffect(() => void yuna.agent('GET', '/v1/diagnostics').then(setDiagnostics), []);
	return (
		<section>
			<h1>Browser & permissions</h1>
			<p>
				Yuna acts in its own Chrome profile (“Yuna Managed Browser”), never your personal profile. Its control port listens on this computer only.
			</p>
			<Row label="Yuna browser" hint={diagnostics?.browser?.connected ? diagnostics.browser.browser : 'Not running'}>
				<button onClick={() => yuna.openBrowser()}>Open</button>
			</Row>
			<h2>Sites Yuna may act on</h2>
			<p className="muted">Profile data is only typed into, and forms only submitted on, these sites. Change YUNA_ALLOWED_DOMAINS in .env and redeploy.</p>
			<ul className="chips">{(diagnostics?.allowed_domains ?? []).map((d: string) => <li key={d}>{d}</li>)}</ul>
			<h2>Always asks first</h2>
			<ul className="plain">
				<li>Submitting a form, placing an order, or ticking a declaration.</li>
				<li>Anything after the details changed since you approved.</li>
				<li>Typing your details on a different site than the one you started on (refused).</li>
			</ul>
			<p className="muted">Yuna never solves CAPTCHAs or sign-in challenges; it pauses and hands them to you. Connection: {status?.connection}.</p>
		</section>
	);
}

function Profile() {
	const [facts, setFacts] = useState<Record<string, any>>({});
	const [editing, setEditing] = useState<string | null>(null);
	const [draft, setDraft] = useState('');
	const load = () => yuna.agent('GET', '/v1/profile').then((p: any) => setFacts(p?.error ? {} : p));
	useEffect(() => void load(), []);
	return (
		<section>
			<h1>Profile</h1>
			<p className="muted">Facts Yuna may use to fill forms. Encrypted on this computer. The demo profile is fictional.</p>
			<table className="table">
				<thead><tr><th>Fact</th><th>Value</th><th>Source</th><th /></tr></thead>
				<tbody>
					{Object.values(facts).map((fact: any) => (
						<tr key={fact.key}>
							<td>{fact.label}</td>
							<td>
								{editing === fact.key ? (
									<form onSubmit={(e) => (e.preventDefault(), yuna.agent('PUT', `/v1/profile/${fact.key}`, { label: fact.label, value: draft }).then(() => (setEditing(null), load())))}>
										<input value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={`New value for ${fact.label}`} autoFocus />
									</form>
								) : (
									fact.value
								)}
							</td>
							<td className="muted">{fact.source}</td>
							<td className="actions">
								<button onClick={() => (setEditing(fact.key), setDraft(fact.value))}>Edit</button>
								<button onClick={() => yuna.agent('DELETE', `/v1/profile/${fact.key}`).then(load)}>Delete</button>
							</td>
						</tr>
					))}
				</tbody>
			</table>
			<button onClick={() => yuna.agent('GET', '/v1/export').then((data: any) => download('yuna-export.json', data))}>Export everything</button>
		</section>
	);
}

const LIVE_VOICES: Array<[string, string]> = [
	['Sulafat', 'warm'],
	['Achernar', 'soft'],
	['Vindemiatrix', 'gentle'],
	['Aoede', 'breezy'],
	['Despina', 'smooth'],
	['Leda', 'youthful'],
	['Kore', 'firm'],
	['Callirrhoe', 'easy-going'],
	['Zephyr', 'bright'],
	['Puck', 'upbeat'],
	['Charon', 'informative'],
	['Achird', 'friendly'],
];

const PREFERENCE_LABELS: Record<string, string> = {
	language: 'Language',
	music_service: 'Music service',
	favourite_song: 'Favourite song',
	favourite_artist: 'Favourite artist',
	vocabulary: 'Words to recognise',
	name: 'What to call you',
	apps: 'App names',
};

function Memory() {
	const [items, setItems] = useState<Record<string, { value: string; source: string; updated_at: number }>>({});
	const load = () => yuna.agent('GET', '/v1/preferences').then((p: any) => setItems(p && !p.error ? p : {}));
	useEffect(() => void load(), []);
	const entries = Object.entries(items);
	return (
		<section>
			<h1>Memory</h1>
			<p className="muted">
				Yuna remembers only what you ask it to (“remember that my favourite song is Pearls”). Stored encrypted on this computer. Within one conversation Yuna also keeps short-term context (the last song, the last files it found); that is forgotten when Yuna restarts.
			</p>
			{entries.length === 0 && <p>Nothing remembered yet.</p>}
			{entries.map(([key, item]) => (
				<div key={key} className="item row-between">
					<div>
						<strong>{PREFERENCE_LABELS[key] ?? key}</strong>: <span lang="mul">{item.value}</span>
						<p className="muted small">
							{item.source} · {new Date(item.updated_at).toLocaleString()}
						</p>
					</div>
					<button onClick={() => yuna.agent('DELETE', `/v1/preferences/${key}`).then(load)}>Forget</button>
				</div>
			))}
		</section>
	);
}

function Workflows() {
	const [items, setItems] = useState<any[]>([]);
	const load = () => yuna.agent('GET', '/v1/workflows').then((w: any) => setItems(Array.isArray(w) ? w : []));
	useEffect(() => void load(), []);
	return (
		<section>
			<h1>Workflows</h1>
			<p className="muted">Saved with “Remember how you did that”. They store structure and steps, never your values or passwords.</p>
			{items.length === 0 && <p>No saved workflows yet.</p>}
			{items.map((wf) => (
				<details key={wf.workflow_id} className="item">
					<summary>
						<strong>{wf.name}</strong> · used {wf.success_count}× · last {new Date(wf.last_success).toLocaleString()}
					</summary>
					<p className="muted">Asks you for: {wf.body.required_inputs.join(', ') || 'nothing'} · Sites: {wf.body.permitted_domains.join(', ')}</p>
					<pre>{JSON.stringify(wf.body.steps, null, 2)}</pre>
					<button onClick={() => yuna.agent('DELETE', `/v1/workflows/${wf.workflow_id}`).then(load)}>Delete</button>
				</details>
			))}
		</section>
	);
}

function Activity() {
	const [items, setItems] = useState<any[]>([]);
	const load = () => yuna.agent('GET', '/v1/activity').then((a: any) => setItems(Array.isArray(a) ? a : []));
	useEffect(() => {
		void load();
		return yuna.on.event((event: any) => event.event_type === 'task_updated' && void load());
	}, []);
	return (
		<section>
			<h1>Activity</h1>
			<p className="muted">Task outcomes, with evidence on request. No audio, screenshots or page contents are kept.</p>
			{items.map((item, i) => (
				<details key={i} className="item">
					<summary>
						<span className={`badge ${item.status}`}>{item.status.replace('_', ' ')}</span> {item.summary} <span className="muted">· {new Date(item.at).toLocaleString()}</span>
					</summary>
					<ul className="plain small">{item.evidence.filter(Boolean).map((e: string) => <li key={e}>{e}</li>)}</ul>
				</details>
			))}
			{items.length > 0 && <button onClick={() => yuna.agent('DELETE', '/v1/activity').then(load)}>Clear activity</button>}
		</section>
	);
}

function Appearance({ settings, update }: SectionProps) {
	return (
		<section>
			<h1>Appearance & accessibility</h1>
			<Row label="Dashboard theme" hint="Yuna’s capsule always stays night-black so it floats nicely over any app.">
				<select value={settings.theme === 'light' ? 'light' : 'dark'} onChange={(e) => update({ theme: e.target.value as Settings['theme'] })}>
					<option value="dark">Night ✦</option>
					<option value="light">Day</option>
				</select>
			</Row>
			<Row label="Reduce motion" hint="Instant changes and gentle fades instead of movement.">
				<select value={settings.reducedMotion} onChange={(e) => update({ reducedMotion: e.target.value as Settings['reducedMotion'] })}>
					<option value="system">Match Windows</option>
					<option value="on">On</option>
					<option value="off">Off</option>
				</select>
			</Row>
			<Row label="High contrast">
				<Toggle checked={settings.highContrast} onChange={(v) => update({ highContrast: v })} />
			</Row>
			<Row label="Text size">
				<PillSlider label="Text" min={0.9} max={1.5} step={0.05} value={settings.textScale} onChange={(v) => update({ textScale: v })} format={(v) => `${Math.round(v * 100)}%`} />
			</Row>
			<Row label="Hide Yuna from screenshots and recordings" hint="On by default. Turn off to record a demo with the capsule visible; Yuna then also appears in its own screen look.">
				<Toggle checked={settings.hideFromCapture} onChange={(v) => update({ hideFromCapture: v })} />
			</Row>
		</section>
	);
}

function Diagnostics() {
	const [data, setData] = useState<any>(null);
	const load = () => yuna.agent('GET', '/v1/diagnostics').then(setData);
	useEffect(() => void load(), []);
	return (
		<section>
			<h1>Diagnostics</h1>
			{!data || data.error ? (
				<p className="warning">The Yuna service isn’t reachable. Run <code>scripts/deploy.ps1</code>.</p>
			) : (
				<dl className="kv">
					<dt>Service</dt><dd>ok · session {data.agent.session_id}</dd>
					<dt>Mode</dt><dd>{data.mode === 'gemini' ? 'Gemini' : 'Local (Gemini not connected)'}</dd>
					<dt>Gemini</dt><dd>{!data.gemini.configured ? 'No key configured' : data.gemini.ok ? `reasoning ${data.gemini.reasoning_model}, live ${data.gemini.live_model ?? 'none'}` : data.gemini.detail}</dd>
					<dt>Local speech</dt><dd>{data.stt.ok ? `Whisper ${data.stt.model} (${data.stt.compute_type}), loaded in ${data.stt.load_ms} ms` : 'warming up or down'}</dd>
					<dt>Browser</dt><dd>{data.browser.connected ? data.browser.browser : 'not running'}</dd>
					<dt>Profile encryption</dt><dd>{data.data_encryption ? 'on' : 'OFF'}</dd>
				</dl>
			)}
			<button onClick={() => yuna.agent('POST', '/v1/diagnostics/gemini').then(load)}>Check Gemini again</button>
		</section>
	);
}

function About() {
	return (
		<section>
			<h1>About Yuna</h1>
			<p>Yuna AI — your intention is the interface. Version 0.1.0 (development build, unsigned).</p>
			<h2>Built on open source</h2>
			<ul className="plain">
				<li><strong>Browser Use</strong> 1.0.11 (MIT) — domain rules reused for Yuna’s permission gate; agent available for research tasks.</li>
				<li><strong>Clicky</strong> by Farza (MIT) — the pointing-companion interaction was ported as concepts; its macOS code doesn’t run on Windows.</li>
				<li><strong>faster-whisper</strong> (MIT) with OpenAI Whisper weights (MIT) — local speech recognition.</li>
				<li><strong>Google Gen AI SDK</strong> (Apache-2.0) — Gemini, when a key is configured.</li>
				<li><strong>Electron</strong>, <strong>React</strong>, <strong>FastAPI</strong> (MIT).</li>
			</ul>
			<p className="muted">Full list: THIRD_PARTY_NOTICES.md in the project.</p>
		</section>
	);
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
	return (
		<div className="row">
			<div>
				<div className="row-label">{label}</div>
				{hint && <div className="row-hint">{hint}</div>}
			</div>
			<div className="row-control">{children}</div>
		</div>
	);
}

function Toggle({ checked, onChange }: { checked: boolean; onChange: (value: boolean) => void }) {
	return <button role="switch" aria-checked={checked} className={`switch ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)}><span /></button>;
}

function download(name: string, data: unknown) {
	const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
	const a = document.createElement('a');
	a.href = url;
	a.download = name;
	a.click();
	URL.revokeObjectURL(url);
}

createRoot(document.getElementById('root')!).render(<App />);
