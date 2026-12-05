// Every settings panel. Each control reads and writes real state: the shell's settings.json (through main), the Yuna
// service's encrypted store (through main's route allowlist), or Windows itself (login item). Where something isn't
// implemented, the row says so instead of pretending.
import { Check, Copy, Lock, Play, RefreshCw, Search, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { AppInfo, Settings } from '../../../shared/contracts';
import { type Actions, CardView } from '../../components/Capsule';
import { cardForTask } from '../../components/view';
import { AudioManager } from '../../lib/audio';
import { englishVoices } from '../../lib/speech';
import { mockView } from '../mock';
import { relative } from '../sections/LiveControl';
import { type ActivityItem, api, type Diagnostics, type Preference, type ProfileFact, type Workflow, yuna } from '../service';
import { useYuna } from '../store';
import { Confirm, Group, Pill, Row, Segmented, Select, Slider, Toggle } from './controls';

type Update = (patch: Partial<Settings>) => void;

// ------------------------------------------------------------------ General

export function General({ openTab }: { openTab: (tab: string) => void }) {
	const { settings, status, update } = useYuna();
	const [info, setInfo] = useState<AppInfo | null>(null);
	const [recording, setRecording] = useState(false);
	useEffect(() => void yuna.appInfo().then(setInfo), [settings.launchAtLogin]);
	useEffect(() => {
		if (!recording) return;
		const onKey = (event: KeyboardEvent) => {
			event.preventDefault();
			event.stopPropagation();
			if (event.key === 'Escape') return setRecording(false);
			if (['Control', 'Shift', 'Alt', 'Meta'].includes(event.key)) return;
			const mods = [event.ctrlKey && 'Control', event.altKey && 'Alt', event.shiftKey && 'Shift'].filter(Boolean) as string[];
			if (!mods.length) return;
			const key = event.code === 'Space' ? 'Space' : event.key.length === 1 ? event.key.toUpperCase() : event.key;
			void update({ hotkey: [...mods, key].join('+') });
			setRecording(false);
		};
		window.addEventListener('keydown', onKey, true);
		return () => window.removeEventListener('keydown', onKey, true);
	}, [recording]);
	const windowsSays = info ? (info.loginItem ? 'Windows will start Yuna at sign-in.' : 'Not in Windows’ startup list.') : '';
	return (
		<>
			<Group title="Startup">
				<Row id="login" label="Launch on startup" hint={<>Start Yuna quietly in the tray when you sign in. {windowsSays}{info && !info.packaged ? ' Development build: Windows starts Electron with this project folder.' : ''}</>}>
					<Toggle label="Launch on startup" checked={settings.launchAtLogin} onChange={(v) => void update({ launchAtLogin: v })} />
				</Row>
				<Row id="minimized" label="Start minimized" hint="Open in the tray without showing this window. Ctrl + Space still works.">
					<Toggle label="Start minimized" checked={settings.startMinimized} onChange={(v) => void update({ startMinimized: v })} />
				</Row>
				<Row id="tray" label="System tray" hint="Closing this window keeps Yuna running in the tray. Use Quit to stop her completely.">
					<button className="h-btn is-small is-ghost" onClick={() => yuna.quit()} disabled={!yuna.connected}>
						Quit Yuna
					</button>
				</Row>
			</Group>
			<Group title="Floating assistant">
				<Row id="visibility" label="Show the floating assistant" hint="Off is voice-only: Yuna listens, speaks and acts without showing anything. The tray still shows the microphone state.">
					<Toggle label="Show the floating assistant" checked={!settings.invisible} onChange={(v) => void update({ invisible: !v })} />
				</Row>
				<Row id="listen-on-open" label="Start listening when opened" hint="Off: the shortcut opens a typed command box only.">
					<Toggle label="Start listening when opened" checked={settings.listenOnActivate} onChange={(v) => void update({ listenOnActivate: v })} />
				</Row>
			</Group>
			<Group
				title="Keyboard shortcut"
				note={
					<>
						Tap to show or hide, hold to talk. Hold time is in{' '}
						<button className="h-link" onClick={() => openTab('voice')}>
							Voice & audio
						</button>
						. Ctrl + Y is deliberately unused (it’s Redo in almost every app).
					</>
				}
			>
				<Row
					id="shortcut"
					label="Summon Yuna"
					hint={status.hotkey.registered ? `Active now: ${status.hotkey.accelerator.replace('Control', 'Ctrl')}. If another app owns it, Yuna falls back to Ctrl+Alt+Space, then Ctrl+Shift+Space.` : 'No shortcut is registered right now. Use the tray, or pick another one.'}
					status={status.hotkey.detail ? <Pill tone="warn">fallback</Pill> : null}
				>
					<button className={`h-btn is-small ${recording ? 'is-primary' : 'is-ghost'}`} onClick={() => setRecording((r) => !r)} aria-live="polite">
						{recording ? 'Press the new shortcut… (Esc cancels)' : settings.hotkey.replace('Control', 'Ctrl')}
					</button>
				</Row>
				{status.hotkey.detail && <p className="s-warn">{status.hotkey.detail}</p>}
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Voice & audio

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

export function Voice() {
	const { settings, status, update } = useYuna();
	const [inputs, setInputs] = useState<MediaDeviceInfo[]>([]);
	const [outputs, setOutputs] = useState<MediaDeviceInfo[]>([]);
	const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
	const [level, setLevel] = useState(0);
	const [testing, setTesting] = useState(false);
	const [results, setResults] = useState<string[]>([]);
	const manager = useRef<AudioManager | null>(null);
	useEffect(() => {
		const list = () =>
			navigator.mediaDevices.enumerateDevices().then((all) => {
				setInputs(all.filter((d) => d.kind === 'audioinput' && d.deviceId !== 'default' && d.deviceId !== 'communications'));
				setOutputs(all.filter((d) => d.kind === 'audiooutput' && d.deviceId !== 'default' && d.deviceId !== 'communications'));
			});
		void list();
		navigator.mediaDevices.addEventListener('devicechange', list);
		const load = () => setVoices(englishVoices());
		load();
		speechSynthesis.addEventListener('voiceschanged', load);
		return () => {
			navigator.mediaDevices.removeEventListener('devicechange', list);
			speechSynthesis.removeEventListener('voiceschanged', load);
			void manager.current?.close();
		};
	}, []);

	async function toggleTest() {
		if (testing) {
			await manager.current?.close();
			setTesting(false);
			setLevel(0);
			return;
		}
		if (status.micMuted) {
			setResults((r) => [...r.slice(-3), 'The microphone is muted. Unmute it to test.']);
			return;
		}
		// An explicit, temporary test: a level meter and the "Hey Yuna" check, on this computer. Closed when you stop.
		manager.current = new AudioManager({
			level: (rms) => setLevel(Math.min(1, Math.sqrt(rms) * 3.2)),
			speechStart: () => undefined,
			utterance: async (wav) => {
				const result = await yuna.wakeTest(wav);
				setResults((r) => [...r.slice(-3), result?.wake ? 'Heard “Hey Yuna”.' : result?.error ? String(result.error) : 'Speech heard, but not the wake phrase.']);
			},
			liveChunk: () => undefined,
			error: (message) => setResults((r) => [...r.slice(-3), message]),
		});
		manager.current.sensitivity = settings.wakeSensitivity;
		try {
			await manager.current.open(settings.micDeviceId);
			manager.current.setRoute('wake');
			setTesting(true);
		} catch {
			setTesting(false);
		}
	}

	return (
		<>
			<Group title="Devices">
				<Row id="mic" label="Microphone">
					<Select label="Microphone" value={settings.micDeviceId} onChange={(v) => void update({ micDeviceId: v })} options={[['default', 'Windows default'], ...inputs.map((d): [string, string] => [d.deviceId, d.label || 'Microphone'])]} />
				</Row>
				<Row id="speaker" label="Speaker" hint="For Gemini Live’s voice and Yuna’s sounds. The local Windows voice always uses the Windows default output.">
					<Select label="Speaker" value={settings.speakerDeviceId} onChange={(v) => void update({ speakerDeviceId: v })} options={[['default', 'Windows default'], ...outputs.map((d): [string, string] => [d.deviceId, d.label || 'Speaker'])]} />
				</Row>
				<Row id="mic-test" label="Test the microphone" hint="Watch the meter and say “Hey Yuna” a few times. Checked on this computer only; nothing is kept.">
					<button className={`h-btn is-small ${testing ? 'is-primary' : 'is-ghost'}`} onClick={() => void toggleTest()} disabled={!yuna.connected}>
						{testing ? 'Stop test' : 'Start test'}
					</button>
				</Row>
				<div className="s-meter" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
					<span style={{ transform: `scaleX(${level})` }} />
				</div>
				{results.length > 0 && (
					<ul className="s-results" aria-live="polite">
						{results.map((line, i) => (
							<li key={i}>{line}</li>
						))}
					</ul>
				)}
			</Group>
			<Group title="Wake phrase" note="The phrase is “Hey Yuna” (or “Eh Yuna”). It’s built in, and can’t be changed yet.">
				<Row id="wake" label="Listen for “Hey Yuna”" hint="Off by default. Detection runs on this computer; nothing is sent until the phrase is heard. The tray shows when it’s on.">
					<Toggle label="Listen for Hey Yuna" checked={settings.ambientWake} onChange={(v) => void update({ ambientWake: v })} disabled={status.micMuted} />
				</Row>
				<Row id="bare" label="Also wake on just “Yuna”" hint="May trigger more often by accident.">
					<Toggle label="Also wake on just Yuna" checked={settings.allowBareYuna} onChange={(v) => void update({ allowBareYuna: v })} />
				</Row>
				<Row id="sensitivity" label="Voice sensitivity" hint="Higher hears quieter speech, and more background noise.">
					<Slider label="Voice sensitivity" min={0} max={1} step={0.05} value={settings.wakeSensitivity} onChange={(v) => void update({ wakeSensitivity: v })} format={(v) => `${Math.round(v * 100)}`} />
				</Row>
			</Group>
			<Group title="Push to talk">
				<Row id="ptt-hold" label="Hold time" hint="Holding the shortcut longer than this starts push-to-talk; a quicker tap shows or hides Yuna.">
					<Select label="Hold time" value={settings.holdToTalkMs} onChange={(v) => void update({ holdToTalkMs: v })} options={[200, 250, 350, 500].map((ms): [number, string] => [ms, `${ms} ms`])} />
				</Row>
				<Row id="verbatim" label="Type exactly what I say" hint="Off: fillers are removed and punctuation fixed, keeping your words and language. On: verbatim.">
					<Toggle label="Type exactly what I say" checked={settings.verbatimDictation} onChange={(v) => void update({ verbatimDictation: v })} />
				</Row>
			</Group>
			<Group title="Yuna’s voice">
				<Row id="engine" label="Voice engine" hint="Gemini Live needs Gemini connected. Local uses Whisper on this computer and the Windows voice.">
					<Select label="Voice engine" value={settings.voiceMode} onChange={(v) => void update({ voiceMode: v })} options={[['auto', 'Automatic'], ['gemini-live', 'Gemini Live'], ['local-whisper', 'Local (Whisper)']]} />
				</Row>
				<Row id="live-voice" label="Gemini Live voice" hint="Used from the next conversation. Every voice speaks English and Nepali.">
					<Select label="Gemini Live voice" value={settings.liveVoice} onChange={(v) => void update({ liveVoice: v })} options={LIVE_VOICES.map(([name, tone]): [string, string] => [name, `${name} · ${tone}`])} />
				</Row>
				<Row id="spoken" label="Spoken replies" hint="Screen reader only: Yuna stays quiet and your screen reader announces instead, so two voices never overlap.">
					<Select label="Spoken replies" value={settings.speech} onChange={(v) => void update({ speech: v })} options={[['voice', 'Yuna speaks'], ['screen-reader', 'Screen reader only'], ['off', 'Text only']]} />
				</Row>
				<Row id="local-voice" label="Local voice" hint="The Windows voice used in local mode.">
					<Select label="Local voice" value={settings.voiceName} onChange={(v) => void update({ voiceName: v })} options={[['', 'Automatic'], ...voices.map((v): [string, string] => [v.name, v.name])]} />
				</Row>
				<Row id="rate" label="Speaking rate" hint="Local voice only.">
					<Slider label="Speaking rate" min={0.7} max={1.5} step={0.05} value={settings.speechRate} onChange={(v) => void update({ speechRate: v })} format={(v) => `${v.toFixed(2)}×`} />
				</Row>
				<Row id="volume" label="Volume">
					<Slider label="Volume" min={0} max={1} step={0.05} value={settings.volume} onChange={(v) => void update({ volume: v })} format={(v) => `${Math.round(v * 100)}`} />
				</Row>
				<Row id="sounds" label="Soft sounds" hint="Short tones for open, question and done.">
					<Toggle label="Soft sounds" checked={settings.sounds} onChange={(v) => void update({ sounds: v })} />
				</Row>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ AI & providers

export function Ai() {
	const [data, setData] = useState<Diagnostics | null | undefined>(undefined);
	const [checking, setChecking] = useState(false);
	const load = () => void api.diagnostics().then(setData);
	useEffect(load, []);
	const g = data?.gemini;
	const tone = !data ? 'off' : g?.ok ? 'ok' : g?.configured ? 'warn' : 'off';
	return (
		<>
			<Group title="Gemini">
				<Row
					id="gemini"
					label="Connection"
					status={<Pill tone={tone}>{data === undefined ? 'checking…' : !data ? 'service offline' : g?.ok ? 'connected' : g?.configured ? 'problem' : 'no key'}</Pill>}
					hint={data === undefined ? 'Asking Yuna’s service about Gemini…' : !data ? 'Yuna’s service isn’t reachable, so Gemini can’t be checked. Run scripts/deploy.ps1.' : g?.ok ? `Checked in ${g.check_ms ?? '?'} ms · ${g.models_visible ?? '?'} models visible to this key.` : g?.detail || 'Gemini isn’t configured. Yuna runs in local mode.'}
				>
					<button
						className="h-btn is-small is-ghost"
						disabled={!data || checking}
						onClick={async () => {
							setChecking(true);
							await api.recheckGemini();
							load();
							setChecking(false);
						}}
					>
						<RefreshCw size={13} className={checking ? 'h-spin' : ''} aria-hidden="true" /> Check again
					</button>
				</Row>
				{g?.ok && (
					<dl className="s-kv">
						<dt>Reasoning</dt>
						<dd>
							{g.reasoning_model}
							{g.thinking ? ` · thinking ${g.thinking.toLowerCase()}` : ''}
						</dd>
						<dt>Vision</dt>
						<dd>{g.vision_model ?? g.reasoning_model}</dd>
						<dt>Live voice</dt>
						<dd>{g.live_model ?? 'none'}</dd>
					</dl>
				)}
			</Group>
			<Group title="Credentials">
				<Row
					id="keys"
					label="API keys"
					status={<Pill tone="neutral">{data === undefined ? '…' : !data ? 'unknown' : g?.keys_configured ? `${g.keys_configured} configured` : 'none'}</Pill>}
					hint={
						<>
							Keys live in <code>.env</code> on this computer (<code>GEMINI_API_KEY</code> or <code>GEMINI_API_KEY_1</code>…<code>_9</code>), read only by Yuna’s service. This window never receives them. {g?.key ? `In use: ${g.key}.` : ''} After editing, run <code>scripts/deploy.ps1</code>.
						</>
					}
					disabledReason="Adding or changing keys inside the app isn’t available yet."
				/>
				<Row id="usage" label="Usage" disabledReason="Yuna doesn’t track Gemini usage yet. Google AI Studio shows usage for your keys." />
			</Group>
			<Group title="Fallback">
				<Row id="fallback" label="When Gemini isn’t available" hint="On a quota or auth error, the next configured key takes over. With no working key, Yuna falls back to local mode: Whisper on this computer and the local router (apps, music, volume, files, forms).">
					<Pill tone="neutral">Local mode</Pill>
				</Row>
				<Row id="fallback-other" label="Other AI providers" disabledReason="Only Gemini is supported. No other provider can be configured." />
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Permissions

export function Permissions() {
	const { settings, status, update } = useYuna();
	const [data, setData] = useState<Diagnostics | null>(null);
	useEffect(() => void api.diagnostics().then(setData), []);
	return (
		<>
			<Group title="On this computer" note="These switches are enforced by the desktop shell. When one is off, the request is refused whatever the agent asks, and Yuna tells you why.">
				<Row id="perm-desktop" label="Desktop automation" hint="Open and switch apps, volume, media keys, typing into the app you’re in." status={<Pill tone={status.windows === 'ready' ? 'ok' : 'warn'}>{status.windows === 'ready' ? 'helper ready' : status.windows === 'starting' ? 'helper starting' : 'helper missing'}</Pill>}>
					<Toggle label="Desktop automation" checked={settings.allowDesktop} onChange={(v) => void update({ allowDesktop: v })} />
				</Row>
				<Row id="perm-files" label="File access" hint="Find files and folders by name and open them. Yuna never reads file contents.">
					<Toggle label="File access" checked={settings.allowFiles} onChange={(v) => void update({ allowFiles: v })} />
				</Row>
				<Row id="perm-screen" label="Screen access" hint="Screenshots, and a look at the screen when you ask Yuna to find something (sent to Gemini).">
					<Toggle label="Screen access" checked={settings.allowScreen} onChange={(v) => void update({ allowScreen: v })} />
				</Row>
				<Row id="perm-capture" label="Hide Yuna from screenshots and recordings" hint="On by default. Turn it off to record a demo with the assistant visible.">
					<Toggle label="Hide Yuna from screenshots and recordings" checked={settings.hideFromCapture} onChange={(v) => void update({ hideFromCapture: v })} />
				</Row>
				<Row id="perm-mic" label="Microphone" hint="Muting closes the microphone at once; the Windows microphone indicator goes off.">
					<Toggle label="Microphone muted" checked={status.micMuted} onChange={(v) => yuna.setMuted(v)} disabled={!yuna.connected} />
				</Row>
				<Row id="perm-apps" label="Per-app permissions" disabledReason="Not available yet: permissions apply to all apps." />
			</Group>
			<Group title="Browser">
				<Row id="perm-browser" label="The Yuna browser" hint="A separate Chrome profile (“Yuna Managed Browser”), never your personal one. Its control port listens on this computer only." status={<Pill tone={data?.browser.connected ? 'ok' : 'off'}>{data?.browser.connected ? 'running' : 'not running'}</Pill>}>
					<button className="h-btn is-small is-ghost" onClick={() => yuna.openBrowser()} disabled={!yuna.connected}>
						Open
					</button>
				</Row>
				<div className="s-row" id="set-perm-domains">
					<div className="s-row-text">
						<div className="s-row-label">Sites Yuna may fill and submit on</div>
						<div className="s-row-hint">
							Set by <code>YUNA_ALLOWED_DOMAINS</code> in <code>.env</code>, then redeploy. YouTube playback and opening websites don’t type your details anywhere.
						</div>
						<ul className="s-chips">{(data?.allowed_domains ?? []).map((d) => <li key={d}>{d}</li>)}</ul>
					</div>
				</div>
			</Group>
			<Group title="Always asks first" note="These can’t be turned off. Yuna also never solves CAPTCHAs or sign-in challenges; she pauses and hands them to you.">
				<div className="s-locked" id="set-perm-approval">
					{['Submitting a form, placing an order or paying', 'Ticking a consent or declaration box', 'Anything after the details changed since you approved', 'Typing your details on a different site than the one you started on (refused)'].map((text) => (
						<p key={text}>
							<Lock size={13} aria-hidden="true" /> {text}
						</p>
					))}
				</div>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Profile

const LANGUAGES: Array<[string, string]> = [
	['', 'Not set'],
	['English', 'English'],
	['Nepali', 'नेपाली (Nepali)'],
	['English and Nepali, mixed', 'Both, mixed'],
];

export function Profile() {
	const { status } = useYuna();
	const [prefs, setPrefs] = useState<Record<string, Preference>>({});
	const [facts, setFacts] = useState<Record<string, ProfileFact>>({});
	const [name, setName] = useState('');
	const [saved, setSaved] = useState('');
	const [editing, setEditing] = useState<string | null>(null);
	const [draft, setDraft] = useState('');
	const load = async () => {
		const p = await api.preferences();
		setPrefs(p);
		setName(p.name?.value ?? '');
		setFacts(await api.profile());
	};
	useEffect(() => void load(), [status.connection]);
	const offline = status.connection !== 'connected';
	const setPref = async (key: string, value: string) => {
		if (value.trim()) await api.setPreference(key, value.trim());
		else await api.forget(key);
		setSaved(key);
		setTimeout(() => setSaved(''), 1600);
		await load();
	};
	return (
		<>
			<Group title="About you" note="Saved encrypted in Yuna’s service and given to Gemini’s planner as context. Local mode doesn’t use them yet.">
				<Row id="name" label="Display name" hint="What Yuna calls you." status={saved === 'name' ? <Pill tone="ok">saved</Pill> : null}>
					<form
						className="s-inline-form"
						onSubmit={(e) => {
							e.preventDefault();
							void setPref('name', name);
						}}
					>
						<input className="s-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" aria-label="Display name" disabled={offline} maxLength={80} />
						<button className="h-btn is-small is-ghost" type="submit" disabled={offline || name === (prefs.name?.value ?? '')}>
							Save
						</button>
					</form>
				</Row>
				<Row id="language" label="Preferred language" hint="Yuna always understands English, Nepali and both mixed; this is how she prefers to answer." status={saved === 'language' ? <Pill tone="ok">saved</Pill> : null}>
					<Select label="Preferred language" value={prefs.language?.value ?? ''} onChange={(v) => void setPref('language', v)} options={LANGUAGES.some(([v]) => v === (prefs.language?.value ?? '')) ? LANGUAGES : [...LANGUAGES, [prefs.language!.value, prefs.language!.value]]} disabled={offline} />
				</Row>
			</Group>
			<Group title="Form-filling profile" note="Facts Yuna may type into forms on allowed sites, only after your approval. The demo profile is fictional.">
				<div id="set-facts">
					{Object.keys(facts).length === 0 ? (
						<p className="s-empty">{offline ? 'Connect Yuna’s service to see your profile.' : 'No profile facts yet.'}</p>
					) : (
						<table className="s-table">
							<thead>
								<tr>
									<th>Fact</th>
									<th>Value</th>
									<th>Source</th>
									<th>
										<span className="sr-only">Actions</span>
									</th>
								</tr>
							</thead>
							<tbody>
								{Object.values(facts).map((fact) => (
									<tr key={fact.key}>
										<td>{fact.label}</td>
										<td>
											{editing === fact.key ? (
												<form
													onSubmit={(e) => {
														e.preventDefault();
														void api.setFact(fact.key, fact.label, draft).then(() => (setEditing(null), load()));
													}}
												>
													<input className="s-input" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={`New value for ${fact.label}`} autoFocus />
												</form>
											) : (
												fact.value
											)}
										</td>
										<td className="s-muted">{fact.source}</td>
										<td className="s-actions">
											<button className="h-btn is-tiny is-ghost" onClick={() => (setEditing(fact.key), setDraft(fact.value))}>
												Edit
											</button>
											<button className="h-btn is-tiny is-ghost" onClick={() => void api.deleteFact(fact.key).then(load)} aria-label={`Delete ${fact.label}`}>
												<Trash2 size={13} />
											</button>
										</td>
									</tr>
								))}
							</tbody>
						</table>
					)}
					<button className="h-btn is-small is-ghost" onClick={() => void api.exportAll().then((data) => download('yuna-export.json', data))} disabled={offline}>
						Export everything
					</button>
				</div>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Memory

const PREFERENCE_LABELS: Record<string, string> = {
	language: 'Language',
	music_service: 'Music service',
	favourite_song: 'Favourite song',
	favourite_artist: 'Favourite artist',
	vocabulary: 'Words to recognise',
	name: 'What to call you',
	apps: 'App names',
};

export function Memory() {
	const { status } = useYuna();
	const [items, setItems] = useState<Record<string, Preference>>({});
	const [query, setQuery] = useState('');
	const [editing, setEditing] = useState<string | null>(null);
	const [draft, setDraft] = useState('');
	const [armed, setArmed] = useState(false);
	const load = () => void api.preferences().then(setItems);
	useEffect(load, [status.connection]);
	const entries = Object.values(items).filter((p) => !query || `${PREFERENCE_LABELS[p.key] ?? p.key} ${p.value}`.toLowerCase().includes(query.toLowerCase()));
	return (
		<>
			<Group title="What Yuna remembers" note="Only what you ask her to (“remember that my favourite song is Pearls”), stored encrypted in Yuna’s service on this computer. Short-term context, like the last song or the last files found, lasts until Yuna restarts.">
				<div id="set-memories">
					<div className="s-toolbar">
						<label className="s-search">
							<Search size={14} aria-hidden="true" />
							<input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search memories" aria-label="Search memories" />
						</label>
						<Confirm label="Clear all memories" confirmLabel={`Forget all ${Object.keys(items).length}`} armed={armed} setArmed={setArmed} disabled={!Object.keys(items).length} onConfirm={() => void Promise.all(Object.keys(items).map((k) => api.forget(k))).then(load)} />
					</div>
					{entries.length === 0 ? (
						<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see memories.' : query ? 'Nothing matches.' : 'Nothing remembered yet.'}</p>
					) : (
						<ul className="s-list">
							{entries.map((item) => (
								<li key={item.key}>
									<div className="s-list-main">
										<strong>{PREFERENCE_LABELS[item.key] ?? item.key}</strong>
										{editing === item.key ? (
											<form
												onSubmit={(e) => {
													e.preventDefault();
													void api.setPreference(item.key, draft).then(() => (setEditing(null), load()));
												}}
											>
												<input className="s-input" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={`New value for ${PREFERENCE_LABELS[item.key] ?? item.key}`} autoFocus maxLength={500} />
											</form>
										) : (
											<span lang="mul">{item.value}</span>
										)}
										<span className="s-muted s-small">
											{item.source} · {relative(item.updated_at)}
										</span>
									</div>
									<span className="s-actions">
										<button className="h-btn is-tiny is-ghost" onClick={() => (editing === item.key ? setEditing(null) : (setEditing(item.key), setDraft(item.value)))}>
											{editing === item.key ? 'Cancel' : 'Edit'}
										</button>
										<button className="h-btn is-tiny is-ghost" onClick={() => void api.forget(item.key).then(load)}>
											Forget
										</button>
									</span>
								</li>
							))}
						</ul>
					)}
				</div>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Workflows

export function Workflows() {
	const { status } = useYuna();
	const [items, setItems] = useState<Workflow[]>([]);
	const [armed, setArmed] = useState<string | null>(null);
	const [ran, setRan] = useState<string | null>(null);
	const load = () => void api.workflows().then(setItems);
	useEffect(load, [status.connection]);
	return (
		<Group title="Saved workflows" note="Saved when you say “remember how you did that” after a form. They store the steps and which profile facts go where, never your values or passwords. Renaming isn’t available yet.">
			<div id="set-workflow-list">
				{items.length === 0 ? (
					<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see workflows.' : 'No saved workflows yet.'}</p>
				) : (
					<ul className="s-list">
						{items.map((wf) => (
							<li key={wf.workflow_id}>
								<div className="s-list-main">
									<strong>{wf.name}</strong>
									<span className="s-muted s-small">
										Ran successfully {wf.success_count}× · last {relative(wf.last_success)} · sites: {wf.body.permitted_domains.join(', ')}
									</span>
									<span className="s-muted s-small">Asks you for: {wf.body.required_inputs.join(', ') || 'nothing'}</span>
								</div>
								<span className="s-actions">
									<button
										className="h-btn is-tiny is-ghost"
										onClick={() => {
											void yuna.say(`run ${wf.name} workflow`);
											setRan(wf.workflow_id);
											setTimeout(() => setRan(null), 2500);
										}}
										disabled={status.connection !== 'connected'}
									>
										{ran === wf.workflow_id ? <Check size={13} /> : <Play size={13} />} {ran === wf.workflow_id ? 'Sent' : 'Run'}
									</button>
									<button className="h-btn is-tiny is-ghost" disabled title="Renaming isn’t available yet">
										Rename
									</button>
									<Confirm label="Delete" confirmLabel="Delete" armed={armed === wf.workflow_id} setArmed={(v) => setArmed(v ? wf.workflow_id : null)} onConfirm={() => void api.deleteWorkflow(wf.workflow_id).then(load)} />
								</span>
							</li>
						))}
					</ul>
				)}
			</div>
		</Group>
	);
}

// ------------------------------------------------------------------ Activity

const FILTERS: Array<[string, string, (s: string) => boolean]> = [
	['all', 'All', () => true],
	['done', 'Completed', (s) => s === 'completed' || s === 'partially_completed'],
	['failed', 'Failed', (s) => ['failed', 'blocked', 'outcome_unknown'].includes(s)],
	['stopped', 'Stopped', (s) => s === 'cancelled'],
];

export function ActivityPanel() {
	const { status, task, log } = useYuna();
	const [items, setItems] = useState<ActivityItem[]>([]);
	const [filter, setFilter] = useState('all');
	const [armed, setArmed] = useState(false);
	const load = () => void api.activity().then(setItems);
	useEffect(load, [status.connection, task?.status]);
	const card = cardForTask(task);
	const pending = card && (card.kind === 'question' || card.kind === 'approval') ? card : null;
	const actions: Actions = useMemo(
		() => ({
			stop: () => yuna.stopAll(),
			toggleMic: () => yuna.talk(),
			toggleExpand: () => undefined,
			hide: () => undefined,
			answer: (id, choice) => void yuna.answer(id, choice),
			approve: (id, approve) => void yuna.approve(id, approve),
			submitText: (text) => void yuna.say(text),
			continueTask: () => void yuna.continueTask(),
			openBrowser: () => yuna.openBrowser(),
			openSettings: () => undefined,
			retry: () => location.reload(),
			say: (text) => void yuna.say(text),
		}),
		[],
	);
	const test = FILTERS.find(([id]) => id === filter)![2];
	const commands = log.filter((e) => e.kind === 'you').slice(-8).reverse();
	return (
		<>
			<Group title="Pending">
				<div id="set-pending">
					{pending ? (
						<div className="h-real-card is-live">
							<CardView card={pending} view={mockView({ task, card: pending })} actions={actions} />
						</div>
					) : (
						<p className="s-empty">Nothing is waiting for you.</p>
					)}
				</div>
			</Group>
			{commands.length > 0 && (
				<Group title="Recent commands (this session)">
					<ul className="s-list is-compact">
						{commands.map((c) => (
							<li key={c.id}>
								<span lang="mul">“{c.text}”</span>
								<span className="s-muted s-small">{relative(c.at)}</span>
							</li>
						))}
					</ul>
				</Group>
			)}
			<Group title="History" note="Task outcomes with evidence, kept in Yuna’s service. No audio, screenshots or page contents are stored.">
				<div id="set-history">
					<div className="s-toolbar">
						<Segmented id="activity-filter" label="Filter activity" value={filter} onChange={setFilter} options={FILTERS.map(([id, label]): [string, string] => [id, label])} />
						<Confirm label="Clear history" confirmLabel="Clear all activity" armed={armed} setArmed={setArmed} disabled={!items.length} onConfirm={() => void api.clearActivity().then(load)} />
					</div>
					{items.filter((i) => test(i.status)).length === 0 ? (
						<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see activity.' : 'Nothing here yet.'}</p>
					) : (
						<ul className="s-list">
							{items
								.filter((i) => test(i.status))
								.map((item, i) => (
									<li key={`${item.task_id}-${i}`}>
										<details className="s-details">
											<summary>
												<span className={`h-badge is-${item.status}`}>{item.status.replace(/_/g, ' ')}</span>
												<span lang="mul">{item.summary}</span>
												<span className="s-muted s-small">{relative(item.at)}</span>
											</summary>
											<ul className="s-evidence">
												{item.evidence.filter(Boolean).map((e) => (
													<li key={e}>{e}</li>
												))}
												{item.evidence.filter(Boolean).length === 0 && <li>No evidence recorded.</li>}
											</ul>
										</details>
									</li>
								))}
						</ul>
					)}
				</div>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Appearance

export function Appearance() {
	const { settings, update } = useYuna();
	return (
		<>
			<Group title="Look">
				<Row id="theme" label="Theme" hint="The floating assistant stays night-black in every theme, so it reads over any app.">
					<Segmented id="theme" label="Theme" value={settings.theme} onChange={(v) => void update({ theme: v })} options={[['system', 'System'], ['dark', 'Dark'], ['light', 'Light']]} />
				</Row>
				<Row id="contrast" label="High contrast" hint="Opaque surfaces and solid borders.">
					<Toggle label="High contrast" checked={settings.highContrast} onChange={(v) => void update({ highContrast: v })} />
				</Row>
				<Row id="text" label="Text size">
					<Slider label="Text size" min={0.9} max={1.5} step={0.05} value={settings.textScale} onChange={(v) => void update({ textScale: v })} format={(v) => `${Math.round(v * 100)}%`} />
				</Row>
				<Row id="motion" label="Reduce motion" hint="Instant changes and gentle fades instead of movement.">
					<Segmented id="motion" label="Reduce motion" value={settings.reducedMotion} onChange={(v) => void update({ reducedMotion: v })} options={[['system', 'Match Windows'], ['on', 'On'], ['off', 'Off']]} />
				</Row>
			</Group>
			<Group title="Floating assistant">
				<Row id="size" label="Size">
					<Segmented id="size" label="Floating assistant size" value={settings.capsuleSize} onChange={(v) => void update({ capsuleSize: v })} options={[['compact', 'Compact'], ['regular', 'Regular'], ['large', 'Large']]} />
				</Row>
				<Row id="position" label="Position">
					<Select label="Assistant position" value={settings.edge} onChange={(v) => void update({ edge: v })} options={[['bottom', 'Bottom of the screen'], ['top', 'Top'], ['left', 'Left'], ['right', 'Right']]} />
				</Row>
				<Row id="captions" label="Captions and transcripts" hint="Show what Yuna says, and what she heard you say.">
					<Toggle label="Captions" checked={settings.captions} onChange={(v) => void update({ captions: v })} />
				</Row>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Diagnostics

export function DiagnosticsPanel() {
	const { status, settings, assistant } = useYuna();
	const [data, setData] = useState<Diagnostics | null | undefined>(undefined);
	const [lines, setLines] = useState<string[]>([]);
	const [mic, setMic] = useState<string>('unknown');
	const [copied, setCopied] = useState(false);
	const load = () => {
		void api.diagnostics().then(setData);
		void yuna.logTail().then(setLines);
		void navigator.permissions
			?.query({ name: 'microphone' as PermissionName })
			.then((p) => setMic(p.state))
			.catch(() => setMic('unknown'));
	};
	useEffect(load, []);
	const problems = lines.filter((l) => /refused|error|fail|could not|couldn't|offline|rejected|not found/i.test(l)).slice(-30);
	const checks: Array<[string, 'ok' | 'warn' | 'off', string]> = [
		['Agent connection', status.connection === 'connected' ? 'ok' : 'warn', status.connection === 'connected' ? `connected · session ${data?.agent.session_id ?? '…'}` : status.agentDetail || status.connection],
		['Gemini', data?.gemini.ok ? 'ok' : data?.gemini.configured ? 'warn' : 'off', data === undefined ? 'checking…' : !data ? 'unknown (service offline)' : data.gemini.ok ? `${data.gemini.reasoning_model} · live ${data.gemini.live_model ?? 'none'}` : data.gemini.detail || 'not configured'],
		['Local speech', data?.stt.ok ? 'ok' : 'warn', data?.stt.ok ? `Whisper ${data.stt.model}${data.stt.wake_model ? ` + ${data.stt.wake_model} for wake` : ''} (${data.stt.compute_type})` : 'warming up or down'],
		['Microphone', status.micMuted ? 'warn' : mic === 'denied' ? 'warn' : 'ok', status.micMuted ? 'muted from Yuna' : `${assistant.micOn ? 'open now' : 'closed'} · access ${mic}`],
		['Wake phrase', settings.ambientWake ? 'ok' : 'off', settings.ambientWake ? 'listening for “Hey Yuna” on this computer' : 'off'],
		['Desktop automation', status.windows === 'ready' && data?.desktop.connected ? 'ok' : 'warn', `${status.windows === 'ready' ? `yuna-winhost ${data?.desktop.winhost ?? ''} ready` : `helper ${status.windows}`}${settings.allowDesktop ? '' : ' · turned off in Permissions'}`],
		['Browser automation', data?.browser.connected ? 'ok' : 'off', data?.browser.connected ? `${data.browser.browser} · Yuna profile` : 'the Yuna browser isn’t running (it opens when needed)'],
		['Profile encryption', data?.data_encryption ? 'ok' : 'warn', data ? (data.data_encryption ? 'on' : 'OFF') : 'unknown'],
		['Shortcut', status.hotkey.registered ? 'ok' : 'warn', status.hotkey.registered ? status.hotkey.accelerator.replace('Control', 'Ctrl') : 'not registered'],
	];
	return (
		<>
			<Group title="Checks">
				<div id="set-checks" className="s-checks">
					{checks.map(([name, tone, detail]) => (
						<div key={name} className="s-check">
							<span className={`s-check-dot is-${tone}`} aria-hidden="true" />
							<span className="s-check-name">{name}</span>
							<span className="s-check-detail">{detail}</span>
						</div>
					))}
				</div>
				<div className="s-toolbar">
					<button className="h-btn is-small is-ghost" onClick={load}>
						<RefreshCw size={13} aria-hidden="true" /> Refresh
					</button>
					<button className="h-btn is-small is-ghost" onClick={() => void api.recheckGemini().then(load)} disabled={!data}>
						Check Gemini again
					</button>
				</div>
			</Group>
			<Group title="Recent problems in the log" note="From yuna.log, which by design holds states and timings only, never your words, audio or keys. Anything key-shaped is redacted anyway.">
				<div id="set-logs">
					{problems.length === 0 ? (
						<p className="s-empty">No recent problems logged.</p>
					) : (
						<pre className="s-log" tabIndex={0}>
							{problems.join('\n')}
						</pre>
					)}
					<button
						className="h-btn is-small is-ghost"
						onClick={() => {
							void navigator.clipboard.writeText(lines.join('\n'));
							setCopied(true);
							setTimeout(() => setCopied(false), 1500);
						}}
						disabled={!lines.length}
					>
						{copied ? <Check size={13} /> : <Copy size={13} />} {copied ? 'Copied' : 'Copy the last 120 lines'}
					</button>
				</div>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ About

export function About() {
	const [info, setInfo] = useState<AppInfo | null>(null);
	useEffect(() => void yuna.appInfo().then(setInfo), []);
	return (
		<>
			<Group title="Yuna">
				<div id="set-version" className="s-about">
					<img src={`${import.meta.env.BASE_URL}yuna-mark-256.png`} alt="" width={64} height={64} />
					<div>
						<p className="s-about-name">Yuna AI</p>
						<p className="s-muted">Your computer. Just ask.</p>
						<p className="s-small s-muted">
							Version {info?.version ?? '0.1.0'} · {info ? (info.packaged ? 'packaged build' : 'development build, unsigned') : 'development build'} · Electron {info?.electron ?? '?'} · Chromium {info?.chrome?.split('.')[0] ?? '?'}
						</p>
						{info && <p className="s-small s-muted">Settings: {info.settingsFile} · Log: {info.logFile}</p>}
					</div>
				</div>
			</Group>
			<Group title="Built on open source" note="Full list with licence texts: THIRD_PARTY_NOTICES.md in the project.">
				<ul className="s-credits" id="set-credits">
					<li><strong>Browser Use</strong> 1.0.11 · MIT · domain rules reused for Yuna’s permission gate</li>
					<li><strong>Clicky</strong> by Farza · MIT · the pointing-companion interaction, ported as concepts</li>
					<li><strong>faster-whisper</strong> · MIT, with OpenAI Whisper weights · MIT · local speech recognition</li>
					<li><strong>Google Gen AI SDK</strong> · Apache-2.0 · Gemini</li>
					<li><strong>Electron</strong>, <strong>React</strong>, <strong>Vite</strong>, <strong>FastAPI</strong> · MIT</li>
					<li><strong>Motion</strong> · MIT · animation · <strong>Lucide</strong> · ISC · icons</li>
					<li><strong>public-apis</strong> list · MIT · source for the Nexus adapters (Open-Meteo, Frankfurter, Currency-api, Wikipedia)</li>
				</ul>
			</Group>
		</>
	);
}

function download(name: string, data: unknown) {
	const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
	const a = document.createElement('a');
	a.href = url;
	a.download = name;
	a.click();
	URL.revokeObjectURL(url);
}

export type { Update };
