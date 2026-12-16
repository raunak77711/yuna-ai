// Every settings panel. Each control reads and writes real state: the shell's settings.json (through main), the Yuna
// service's encrypted store (through main's route allowlist), or Windows itself (login item). Where something isn't
// implemented, the row says so instead of pretending.
import { Check, Copy, Lock, Play, RefreshCw, Search, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { AppInfo, BlockedApp, Settings } from '../../../shared/contracts';
import { fromLocalInput, type Reminder, REPEATS, repeatLabel, toLocalInput } from '../../../shared/reminders';
import { type Actions, CardView } from '../../components/Capsule';
import { cardForTask } from '../../components/view';
import { AudioManager } from '../../lib/audio';
import { englishVoices, Speaker } from '../../lib/speech';
import { mockView } from '../mock';
import { relative } from '../sections/LiveControl';
import { type ActivityItem, type AiStatus, api, type AuditEntry, type CloudRole, type Diagnostics, type Gpu, type Preference, type ProfileFact, type Role, type SiteGrant, type Workflow, yuna } from '../service';
import { useYuna } from '../store';
import { Confirm, Group, Pill, Row, Segmented, Select, Slider, Toggle } from './controls';
import { AskingMode, SignIns } from './today';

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
				<Row id="resting" label="When Yuna is idle" hint="A tiny logo you can drag anywhere (click it to talk), or nothing at all. Say “go into the shadows” for the logo, “invisible” for nothing, “arise” to bring her back.">
					<Segmented id="resting-state" label="When Yuna is idle" value={settings.restingState} onChange={(v) => void update({ restingState: v })} options={[['tiny', 'Tiny logo'], ['hidden', 'Hidden']]} />
				</Row>
				<Row id="idle-seconds" label="Shrink back after" hint="How long Yuna stays open after she's done, before returning to the resting state. She stays while she asks, waits for approval, works or reads.">
					<Slider label="Shrink back after" min={3} max={60} step={1} value={settings.idleSeconds} onChange={(v) => void update({ idleSeconds: v })} format={(v) => `${v} s`} />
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
	const [natural, setNatural] = useState<{ ready: boolean; loading: boolean; error: string; voices: Array<{ id: string; name: string; tone: string }> } | null>(null);
	const [previewing, setPreviewing] = useState(false);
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
	// Yuna's own voice only changes while it is loading (the first time, in the background): ask once, and again only until it has.
	useEffect(() => {
		let alive = true;
		let timer = 0;
		const poll = () =>
			void yuna.localVoice().then((state) => {
				if (!alive) return;
				setNatural(state);
				if (state?.loading) timer = window.setTimeout(poll, 3000);
			});
		poll();
		return () => {
			alive = false;
			window.clearTimeout(timer);
		};
	}, [settings.localVoice]);

	/** One sentence the way a reply would sound: the chosen voice, speed, volume and speaker. Pressing it again stops it. */
	const sample = 'Hi, I’m Yuna. This is how I sound when I read your replies aloud.';
	const previewer = useMemo(() => {
		const made = new Speaker();
		made.synthesize = (text, voice, speed) => yuna.speak(text, voice, speed);
		return made;
	}, []);
	useEffect(() => () => previewer.cancel(), [previewer]); // leaving the page ends it; it never talks on in the background
	function preview() {
		if (previewing) {
			previewer.cancel();
			setPreviewing(false); // a sentence still being made has no end to report
			return;
		}
		setPreviewing(true); // from the press, not from the first sound: a second press stops it rather than queuing another
		previewer.engine = settings.localVoice ?? 'natural';
		previewer.naturalVoice = settings.naturalVoice || 'af_bella';
		previewer.voiceName = settings.voiceName;
		previewer.rate = settings.speechRate;
		previewer.volume = settings.volume;
		previewer.sinkId = settings.speakerDeviceId;
		previewer.read(sample, () => setPreviewing(false));
	}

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
				<Row id="local-engine" label="Offline voice" hint={natural?.ready ? 'Yuna’s own soft female voice, made on this computer. Nothing is sent anywhere.' : natural?.loading ? 'Getting Yuna’s voice ready (about 120 MB, once). The Windows voice speaks until it’s done.' : natural?.error ? `Yuna’s own voice isn’t available (${natural.error}). The Windows voice is used.` : 'Yuna’s own soft female voice, made on this computer. Used when Gemini Live isn’t.'}>
					<Select label="Offline voice" value={settings.localVoice} onChange={(v) => void update({ localVoice: v })} options={[['natural', 'Yuna’s natural voice'], ['windows', 'Windows voice']]} />
				</Row>
				{settings.localVoice === 'natural' && (
					<Row id="natural-voice" label="Natural voice" hint="Nepali text is read in a Nepali-capable voice automatically. Gemini Live is still the best Nepali voice.">
						<Select label="Natural voice" value={settings.naturalVoice} onChange={(v) => void update({ naturalVoice: v })} options={(natural?.voices?.length ? natural.voices : [{ id: 'af_bella', name: 'Bella', tone: 'bright and expressive' }]).map((v): [string, string] => [v.id, `${v.name} · ${v.tone}`])} />
					</Row>
				)}
				{settings.localVoice === 'windows' && (
					<Row id="local-voice" label="Windows voice" hint="The Windows voice used in local mode.">
						<Select label="Windows voice" value={settings.voiceName} onChange={(v) => void update({ voiceName: v })} options={[['', 'Automatic'], ...voices.map((v): [string, string] => [v.name, v.name])]} />
					</Row>
				)}
				<Row id="preview" label="Hear it" hint="Plays a sentence with the voice, speed and volume above.">
					<button className="h-btn is-small is-ghost" onClick={preview} aria-pressed={previewing}>
						{previewing ? 'Stop' : 'Preview'}
					</button>
					<span className="sr-only" role="status">
						{previewing ? 'Playing the preview.' : ''}
					</span>
				</Row>
				<Row id="rate" label="Speaking rate" hint="Offline voices only; Gemini Live speaks at its own pace.">
					<Slider label="Speaking rate" min={0.7} max={1.5} step={0.05} value={settings.speechRate} onChange={(v) => void update({ speechRate: v })} format={(v) => `${v.toFixed(2)}×`} />
				</Row>
				<Row id="volume" label="Volume">
					<Slider label="Volume" min={0} max={1} step={0.05} value={settings.volume} onChange={(v) => void update({ volume: v })} format={(v) => `${Math.round(v * 100)}`} />
				</Row>
				<Row id="sounds" label="Soft sounds" hint="Short tones for open, question and done.">
					<Toggle label="Soft sounds" checked={settings.sounds} onChange={(v) => void update({ sounds: v })} />
				</Row>
				<Row id="speech-muted" label="Yuna’s voice muted" hint="Say “be quiet” or “mute yourself” to turn it on, “unmute” or “speak again” to turn it off. Captions still show. Separate from the microphone.">
					<Toggle label="Yuna’s voice muted" checked={settings.speechMuted} onChange={(v) => void update({ speechMuted: v })} />
				</Row>
			</Group>
			<Group title="Pauses and silence" note="Silence only ever ends listening or shortens speech. It never answers a question, approves anything or starts a task.">
				<Row id="end-of-speech" label="End of what you say" hint="A pause this long means you've finished. Raise it if Yuna cuts you off mid-sentence.">
					<Slider label="End of what you say" min={400} max={2500} step={50} value={settings.endOfSpeechMs} onChange={(v) => void update({ endOfSpeechMs: v })} format={(v) => `${(v / 1000).toFixed(2)} s`} />
				</Row>
				<Row id="follow-up" label="Keep listening for a follow-up" hint="After Yuna answers, she listens this long for more, then stops listening. She doesn't ask whether you're still there.">
					<Slider label="Keep listening for a follow-up" min={2} max={60} step={1} value={settings.followUpSeconds} onChange={(v) => void update({ followUpSeconds: v })} format={(v) => `${v} s`} />
				</Row>
				<Row id="quiet-after" label="Stop a long reply when you're quiet" hint="If you haven't said anything for this long, a long spoken reply ends after the current sentence (the full text stays on screen). Reading aloud, which you asked for, isn't cut. 0 = never.">
					<Slider label="Stop a long reply when you're quiet" min={0} max={180} step={5} value={settings.quietAfterSeconds} onChange={(v) => void update({ quietAfterSeconds: v })} format={(v) => (v === 0 ? 'Never' : `${v} s`)} />
				</Row>
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ AI & providers

// Model choices offered for download, measured on this project's own test set (docs/validation.md, December 2026): right
// first actions out of 20 new requests, and right places pointed at out of 36 screenshots. Sizes are what a model takes on
// the graphics card while it runs. Nothing is downloaded until the owner presses Download.
const MODEL_CHOICES: Array<{ name: string; role: Role; size: string; note: string }> = [
	{ name: 'qwen3.5:2b', role: 'main', size: '2.4 GB', note: 'Recommended. Does the thinking and the seeing with one model: 16 of 20 requests right in half a second, 36 of 36 places found on screen.' },
	{ name: 'qwen3.5:0.8b', role: 'main', size: '0.5 GB', note: 'For 2 GB cards, or to leave the card free for games. 13 of 20 requests, 26 of 36 places.' },
	{ name: 'qwen3:8b', role: 'main', size: '5.6 GB', note: 'Writes better long answers and code. 16 of 20 requests, one second each. Can’t see pictures.' },
];
const ROLE_LABEL: Record<Role, string> = { main: 'Reasoning', fast: 'Quick decisions', vision: 'Screen understanding', embedding: 'Memory search' };
const CLOUD_LABEL: Record<CloudRole, string> = { main: 'Reasoning and answers', fast: 'Quick decisions', vision: 'Screen understanding (asks before each screenshot)', voice: 'Voice conversation (Gemini Live; your microphone audio)' };
const gb = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

/** The key goes in once and never comes back: the page only learns whether one is saved. */
function GeminiKey({ saved, hybrid, onChange }: { saved: boolean; hybrid: boolean; onChange: () => void }) {
	const [key, setKey] = useState('');
	const [busy, setBusy] = useState(false);
	const [armed, setArmed] = useState(false);
	const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
	const finish = (reply: any, done: string) => {
		setBusy(false);
		setArmed(false);
		const g = reply?.gemini;
		const refused = !reply?.ok ? reply?.error || 'Yuna’s service refused that.' : g?.checked && g.configured && !g.ok ? `Saved, but Gemini didn’t accept it: ${g.detail}` : '';
		if (reply?.ok) setKey('');
		setNote(refused ? { ok: false, text: refused } : { ok: true, text: done });
		onChange();
	};
	return (
		<>
			<Row id="gemini-key" label="Gemini key" status={<Pill tone={saved ? 'ok' : 'off'}>{saved ? 'saved' : 'none saved here'}</Pill>} hint="From Google AI Studio. Encrypted on this PC and never shown again. It’s tried before any key in the settings file.">
				<form
					className="s-inline-form"
					onSubmit={(e) => {
						e.preventDefault();
						setBusy(true);
						setNote(null);
						void api.setGeminiKey(key).then((reply) => finish(reply, hybrid ? `Saved. Gemini is using ${reply?.gemini?.key ?? 'it'}.` : 'Saved. It will be checked when you switch to Hybrid.'));
					}}
				>
					<input className="s-input" type="password" autoComplete="off" spellCheck={false} value={key} onChange={(e) => setKey(e.target.value)} placeholder={saved ? 'Replace the key' : 'Paste your key'} aria-label="Gemini key" maxLength={220} />
					<button className="h-btn is-small" type="submit" disabled={busy || !key.trim()}>
						{busy ? 'Checking…' : 'Save'}
					</button>
				</form>
				{saved && <Confirm label="Remove" confirmLabel="Remove the key" armed={armed} setArmed={setArmed} disabled={busy} onConfirm={() => void api.deleteGeminiKey().then((reply) => finish(reply?.ok ? { ok: true } : reply, 'Removed.'))} />}
			</Row>
			{note && (
				<p className={note.ok ? 's-row-hint' : 's-row-why'} role={note.ok ? 'status' : 'alert'}>
					{note.text}
				</p>
			)}
		</>
	);
}

export function Ai() {
	const [ai, setAi] = useState<AiStatus | null | undefined>(undefined);
	const [gpu, setGpu] = useState<Gpu | null>(null);
	const [data, setData] = useState<Diagnostics | null | undefined>(undefined);
	const [pulling, setPulling] = useState<{ model: string; percent: number; status: string } | null>(null);
	const [problem, setProblem] = useState('');
	const [custom, setCustom] = useState('');
	const [armed, setArmed] = useState('');
	const load = () => {
		void api.aiStatus().then(setAi);
		void yuna.gpu().then(setGpu);
		void api.diagnostics().then(setData);
	};
	useEffect(load, []);
	useEffect(
		() =>
			yuna.on.pullProgress((p) => {
				const percent = p.total ? Math.round(((p.completed ?? 0) / p.total) * 100) : 0;
				setPulling((current) => (current && current.model === p.model ? { model: p.model, percent: percent || current.percent, status: p.status } : current));
			}),
		[],
	);
	const installed = ai?.ollama.installed ?? [];
	const has = (name: string) => installed.includes(name) || installed.includes(`${name}:latest`);
	const save = async (patch: Parameters<typeof api.setAiConfig>[0]) => {
		const result = await api.setAiConfig(patch);
		if (result?.error) setProblem(String(result.error));
		load();
	};
	const download = async (name: string, role?: Role) => {
		setProblem('');
		setPulling({ model: name, percent: 0, status: 'starting' });
		const result = await yuna.pullModel(name);
		setPulling(null);
		if (!result.ok) {
			setProblem(`Download of ${name} stopped: ${result.error}`);
			return;
		}
		if (role && !ai?.models[role]) await save({ models: { [role]: name } });
		else load();
	};
	const hybrid = ai?.mode === 'hybrid';
	const g = data?.gemini;
	if (ai === undefined) return <p className="s-row-hint">Asking Yuna’s service about AI models…</p>;
	if (ai === null) return <p className="s-row-why">Yuna’s service isn’t reachable, so AI settings can’t be shown. The startup bar at the top says what’s wrong.</p>;
	return (
		<>
			<Group title="Where AI runs" note={hybrid ? 'Hybrid: Gemini handles only the jobs switched on below. If the local model fails, Yuna says so; she never falls back to Gemini.' : 'Local only: every AI job runs on this PC. Nothing is sent to Google, not even a key check.'}>
				<Row id="ai-mode" label="Mode">
					<Segmented id="ai-mode" label="Where AI runs" value={ai.mode} onChange={(mode) => void save({ mode })} options={[['local', 'Local only'], ['hybrid', 'Hybrid']]} />
				</Row>
			</Group>
			<Group title="This PC">
				<Row id="ollama" label="Ollama" status={<Pill tone={ai.ollama.ok ? 'ok' : 'warn'}>{ai.ollama.ok ? `running · v${ai.ollama.version}` : 'not running'}</Pill>} hint={ai.ollama.ok ? `${installed.length} model${installed.length === 1 ? '' : 's'} downloaded.` : ai.ollama.detail || 'Yuna starts Ollama by herself when she starts.'}>
					<button className="h-btn is-small is-ghost" onClick={load}>
						<RefreshCw size={13} aria-hidden="true" /> Check again
					</button>
				</Row>
				<Row id="gpu" label="Graphics card" hint={gpu ? `${(gpu.usedMb / 1024).toFixed(1)} of ${(gpu.totalMb / 1024).toFixed(1)} GB in use right now.` : 'No NVIDIA card was found; models would run on the processor, much more slowly.'}>
					{gpu && <Pill tone="neutral">{gpu.name}</Pill>}
				</Row>
				<Row id="performance" label="Performance" hint={ai.light ? 'Light: the model leaves the graphics card two minutes after you last needed it, and comes back in a few seconds.' : 'Full: the model stays loaded for half an hour, so answers start at once.'}>
					<Segmented id="performance" label="Performance" value={ai.performance} onChange={(performance) => void save({ performance })} options={[['auto', 'Automatic'], ['light', 'Light'], ['full', 'Full']]} />
				</Row>
				{ai.ollama.loaded.map((model) => (
					<Row key={model.name} id={`loaded-${model.name}`} label={model.name} hint={`Loaded · ${gb(model.size_vram)} on the graphics card`}>
						<button className="h-btn is-small is-ghost" onClick={() => void api.unloadModel(model.name).then(load)}>
							Unload
						</button>
					</Row>
				))}
			</Group>
			<Group title="Model for each job" note="Choose from models already on this PC. A job with no model says so when you ask for it.">
				{(Object.keys(ROLE_LABEL) as Role[]).map((role) => {
					const state = ai.roles[role];
					const options: Array<[string, string]> = [['', role === 'fast' ? 'Same as reasoning' : 'Not chosen'], ...installed.map((name): [string, string] => [name, name])];
					const current = ai.models[role] ?? '';
					if (current && !options.some(([value]) => value === current)) options.push([current, `${current} (not downloaded)`]);
					return (
						<Row key={role} id={`model-${role}`} label={ROLE_LABEL[role]} status={<Pill tone={state.provider === 'gemini' ? 'neutral' : state.ready ? 'ok' : 'off'}>{state.provider === 'gemini' ? 'Gemini' : state.ready ? 'ready' : 'not ready'}</Pill>} hint={state.provider === 'gemini' ? 'Switched to Gemini below.' : state.detail.replace(/ in Settings → AI.$/, '.') || undefined}>
							<Select label={`${ROLE_LABEL[role]} model`} value={current} onChange={(name) => void save({ models: { [role]: name } })} options={options} />
						</Row>
					);
				})}
			</Group>
			<Group title="Download a model" note="Downloads come from Ollama’s library and stay on this PC. Nothing downloads unless you press Download.">
				{problem && <p className="s-row-why">{problem}</p>}
				<div className="ai-choices">
					{MODEL_CHOICES.map((choice) => (
						<div key={choice.name} className="ai-choice">
							<div>
								<strong>{choice.name}</strong> · {ROLE_LABEL[choice.role]} · {choice.size}
								<small>{choice.note}</small>
								{pulling?.model === choice.name && (
									<div className="ai-progress" role="progressbar" aria-valuenow={pulling.percent} aria-valuemin={0} aria-valuemax={100} aria-label={`Downloading ${choice.name}`}>
										<span style={{ width: `${pulling.percent}%` }} />
									</div>
								)}
							</div>
							{has(choice.name) ? (
								<Confirm label="Remove" confirmLabel={`Remove ${choice.name}?`} armed={armed === choice.name} setArmed={(v) => setArmed(v ? choice.name : '')} onConfirm={() => void api.deleteModel(choice.name).then(load)} />
							) : (
								<button className="h-btn is-small" disabled={!ai.ollama.ok || !!pulling} onClick={() => void download(choice.name, choice.role)}>
									{pulling?.model === choice.name ? `${pulling.percent}%` : 'Download'}
								</button>
							)}
						</div>
					))}
				</div>
				<Row id="ai-custom" label="Another model" hint="Any name from ollama.com/library, e.g. llama3.2:3b.">
					<input className="s-input" value={custom} onChange={(e) => setCustom(e.target.value.trim())} placeholder="name:tag" aria-label="Model name" />
					<button className="h-btn is-small" disabled={!custom || !ai.ollama.ok || !!pulling || !/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,120}$/.test(custom)} onClick={() => void download(custom)}>
						Download
					</button>
				</Row>
			</Group>
			<Group title="Gemini (Hybrid only)" note="Each switch sends that job’s requests to Google. Screenshots and page text still ask you each time before they leave this PC.">
				{(Object.keys(CLOUD_LABEL) as CloudRole[]).map((role) => (
					<Row key={role} id={`cloud-${role}`} label={CLOUD_LABEL[role]} disabledReason={hybrid ? undefined : 'Switch to Hybrid to use Gemini for this.'}>
						<Toggle label={CLOUD_LABEL[role]} disabled={!hybrid} checked={ai.gemini_roles.includes(role)} onChange={(on) => void save({ gemini_roles: on ? [...ai.gemini_roles, role] : ai.gemini_roles.filter((r) => r !== role) })} />
					</Row>
				))}
				<GeminiKey saved={!!g?.saved_key} hybrid={hybrid} onChange={load} />
				<Row id="gemini" label="Connection" status={<Pill tone={!hybrid ? 'off' : g?.ok ? 'ok' : g?.configured ? 'warn' : 'off'}>{!hybrid ? 'not used' : g?.ok ? 'connected' : g?.configured ? (g?.checked ? 'problem' : 'checking…') : 'no key'}</Pill>} hint={!hybrid ? 'Local only never contacts Google.' : g?.ok ? `${g.reasoning_model} · keys: ${g.keys_configured}` : g?.detail || 'Add a key above.'} />
			</Group>
		</>
	);
}


// ------------------------------------------------------------------ Permissions

const SITE_WORDS: Record<string, string> = { click: 'click', fill: 'type', upload: 'attach files', submit: 'submit after your yes', blocked: 'blocked' };

/** Websites the owner has said yes (or no) to. Removing one means Yuna asks again next time. */
function SiteGrants() {
	const [sites, setSites] = useState<SiteGrant[]>([]);
	const load = () => void api.sites().then(setSites);
	useEffect(load, []);
	return (
		<Group title="Websites Yuna may act on" note="Looking, reading and scrolling need no permission. Clicking, typing and attaching are asked once per website. Sending, posting, buying, deleting and uploading still ask every time.">
			{sites.length === 0 && <Row id="perm-sites" label="No websites yet" hint="Yuna asks the first time she needs to click or type on one." />}
			{sites.map((site) => (
				<Row key={site.host} id={`site-${site.host}`} label={site.host} hint={site.capabilities.map((c) => SITE_WORDS[c] ?? c).join(', ')}>
					<button className="h-btn is-small is-ghost" onClick={() => void api.forgetSite(site.host).then(load)} aria-label={`Forget permission for ${site.host}`}>
						Forget
					</button>
					{!site.capabilities.includes('blocked') && (
						<button className="h-btn is-small is-ghost" onClick={() => void api.blockSite(site.host).then(load)} aria-label={`Block ${site.host}`}>
							Block
						</button>
					)}
				</Row>
			))}
		</Group>
	);
}

function BlockedApps() {
	const { settings, status, update } = useYuna();
	const [apps, setApps] = useState<BlockedApp[]>([]);
	const ready = status.windows === 'ready';
	useEffect(() => void (ready ? yuna.apps().then(setApps) : setApps([])), [ready]);
	const blocked = settings.blockedApps;
	const is = (id: string) => blocked.some((app) => app.id.toLowerCase() === id.toLowerCase());
	const choices = apps.filter((app) => !is(app.id));
	return (
		<Group title="Blocked apps" note="Yuna won’t open these, switch to them, type or click in them, or read what they show. Pictures of the whole screen wait until they’re minimised. Blocking a browser doesn’t cover the spare Yuna browser; websites have their own list below.">
			<Row id="perm-apps" label="Block an app" hint="Every other app stays available." disabledReason={ready ? undefined : 'The Windows helper isn’t running, so the list of apps isn’t available.'}>
				<Select
					label="Block an app"
					value=""
					disabled={!ready || !choices.length}
					onChange={(id) => {
						const app = choices.find((choice) => choice.id === id);
						if (app) void update({ blockedApps: [...blocked, app] });
					}}
					options={[['', ready && !apps.length ? 'Loading…' : 'Choose an app'], ...choices.map((app): [string, string] => [app.id, app.name])]}
				/>
			</Row>
			{blocked.map((app) => (
				<Row key={app.id} id={`blocked-${app.id}`} label={app.name} status={<Pill tone="warn">blocked</Pill>}>
					<button className="h-btn is-small is-ghost" onClick={() => void update({ blockedApps: blocked.filter((other) => other.id !== app.id) })} aria-label={`Allow ${app.name}`}>
						Allow
					</button>
				</Row>
			))}
		</Group>
	);
}

export function Permissions() {
	const { settings, status, update } = useYuna();
	const [data, setData] = useState<Diagnostics | null>(null);
	useEffect(() => void api.diagnostics().then(setData), []);
	return (
		<>
			<AskingMode />
			<Group title="On this computer" note="These switches are enforced by the desktop shell. When one is off, the request is refused whatever the agent asks, and Yuna tells you why.">
				<Row id="perm-desktop" label="Desktop automation" hint="Open and switch apps, volume, media keys, typing into the app you’re in." status={<Pill tone={status.windows === 'ready' ? 'ok' : 'warn'}>{status.windows === 'ready' ? 'helper ready' : status.windows === 'starting' ? 'helper starting' : 'helper missing'}</Pill>}>
					<Toggle label="Desktop automation" checked={settings.allowDesktop} onChange={(v) => void update({ allowDesktop: v })} />
				</Row>
				<Row id="perm-files" label="File access" hint="Find files by name, open them, read documents aloud, and attach a file you choose to a website after you say yes.">
					<Toggle label="File access" checked={settings.allowFiles} onChange={(v) => void update({ allowFiles: v })} />
				</Row>
				<Row id="perm-screen" label="Screen access" hint="Screenshots, reading what’s on screen, and watching a window while an indicator shows. It stays on this PC unless you switch Gemini on for it and agree each time.">
					<Toggle label="Screen access" checked={settings.allowScreen} onChange={(v) => void update({ allowScreen: v })} />
				</Row>
				<Row id="perm-camera" label="Camera" hint="Only after you say yes each time, in a window that shows the picture. Nothing is saved until you say so.">
					<Toggle label="Camera" checked={settings.allowCamera} onChange={(v) => void update({ allowCamera: v })} />
				</Row>
				<Row id="perm-capture" label="Hide Yuna from screenshots and recordings" hint="On by default. Turn it off to record a demo with the assistant visible.">
					<Toggle label="Hide Yuna from screenshots and recordings" checked={settings.hideFromCapture} onChange={(v) => void update({ hideFromCapture: v })} />
				</Row>
				<Row id="perm-mic" label="Microphone" hint="Muting closes the microphone at once; the Windows microphone indicator goes off.">
					<Toggle label="Microphone muted" checked={status.micMuted} onChange={(v) => yuna.setMuted(v)} disabled={!yuna.connected} />
				</Row>
			</Group>
			<BlockedApps />
			<Group title="Browser">
				<Row id="perm-browser" label="The Yuna browser" hint="Yuna works in your own browser, with your own sign-ins. This separate Chrome profile is only a spare, for when she can’t; it opens when it’s needed." status={<Pill tone={data?.browser.connected ? 'ok' : 'off'}>{data?.browser.connected ? 'running' : 'not running'}</Pill>}>
					<button className="h-btn is-small is-ghost" onClick={() => yuna.openBrowser()} disabled={!yuna.connected}>
						Open
					</button>
				</Row>
			</Group>
			<SignIns />
			<SiteGrants />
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

// ------------------------------------------------------------------ Reminders

function ReminderForm({ initial, onSave, onCancel, saveLabel }: { initial: { text: string; due: string; recurrence: string }; onSave: (text: string, due: number, recurrence: string) => Promise<unknown>; onCancel?: () => void; saveLabel: string }) {
	const [text, setText] = useState(initial.text);
	const [due, setDue] = useState(initial.due);
	const [recurrence, setRecurrence] = useState(initial.recurrence);
	const [error, setError] = useState('');
	return (
		<form
			className="s-reminder-form"
			onSubmit={(e) => {
				e.preventDefault();
				const ms = fromLocalInput(due);
				if (!text.trim()) return setError('Say what to remind you about.');
				if (ms === null) return setError('Pick a date and time.');
				if (!recurrence && ms < Date.now()) return setError('That time has passed.');
				setError('');
				void onSave(text.trim(), ms, recurrence).then((reply: any) => (reply && reply.error ? setError('Yuna’s service refused that.') : undefined));
			}}
		>
			<input className="s-input" value={text} onChange={(e) => setText(e.target.value)} placeholder="What to remind you about" aria-label="Reminder text" maxLength={500} />
			<input className="s-input" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} aria-label="When" />
			<select className="s-input" value={recurrence} onChange={(e) => setRecurrence(e.target.value)} aria-label="Repeat">
				{REPEATS.map(([value, label]) => (
					<option key={value} value={value}>
						{label}
					</option>
				))}
			</select>
			<button className="h-btn is-tiny" type="submit">
				{saveLabel}
			</button>
			{onCancel && (
				<button className="h-btn is-tiny is-ghost" type="button" onClick={onCancel}>
					Cancel
				</button>
			)}
			{error && <span className="s-error s-small">{error}</span>}
		</form>
	);
}

export function Reminders() {
	const { status } = useYuna();
	const [items, setItems] = useState<Reminder[]>([]);
	const [timezone, setTimezone] = useState('');
	const [editing, setEditing] = useState<string | null>(null);
	const [armed, setArmed] = useState<string | null>(null);
	const [formKey, setFormKey] = useState(0);
	const load = () =>
		void api.reminders().then((r) => {
			setItems(r.reminders);
			setTimezone(r.timezone);
		});
	useEffect(load, [status.connection]);
	const inAnHour = toLocalInput(Math.ceil((Date.now() + 3_600_000) / 300_000) * 300_000);
	return (
		<>
			<Group title="Reminders" note={`Say “remind me tomorrow at 10 AM to call the bank”. Yuna shows a Windows notification and says it aloud. Reminders due while Yuna was closed arrive when she starts. Stored encrypted on this computer${timezone ? `; times are in ${timezone}` : ''}.`}>
				<div id="set-reminder-list">
					{items.length === 0 ? (
						<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see reminders.' : 'No reminders.'}</p>
					) : (
						<ul className="s-list">
							{items.map((r) => (
								<li key={r.reminder_id}>
									{editing === r.reminder_id ? (
										<ReminderForm
											initial={{ text: r.text, due: toLocalInput(r.due_at), recurrence: r.recurrence }}
											saveLabel="Save"
											onCancel={() => setEditing(null)}
											onSave={(text, due_at, recurrence) => api.editReminder(r.reminder_id, { text, due_at, recurrence }).then((reply) => (setEditing(null), load(), reply))}
										/>
									) : (
										<>
											<div className="s-list-main">
												<strong lang="mul">{r.text}</strong>
												<span className="s-muted s-small">
													{new Date(r.due_at).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })} · {repeatLabel(r.recurrence)}
												</span>
											</div>
											<span className="s-actions">
												<button className="h-btn is-tiny is-ghost" onClick={() => setEditing(r.reminder_id)}>
													Edit
												</button>
												<Confirm label="Delete" confirmLabel="Delete" armed={armed === r.reminder_id} setArmed={(v) => setArmed(v ? r.reminder_id : null)} onConfirm={() => void api.deleteReminder(r.reminder_id).then(load)} />
											</span>
										</>
									)}
								</li>
							))}
						</ul>
					)}
				</div>
			</Group>
			<Group title="New reminder">
				<ReminderForm key={formKey} initial={{ text: '', due: inAnHour, recurrence: '' }} saveLabel="Add" onSave={(text, due, recurrence) => api.addReminder(text, due, recurrence).then((reply) => (setFormKey((k) => k + 1), load(), reply))} />
			</Group>
		</>
	);
}

// ------------------------------------------------------------------ Workflows

function RenameWorkflow({ workflow, onDone }: { workflow: Workflow; onDone: () => void }) {
	const [name, setName] = useState(workflow.name);
	const [error, setError] = useState('');
	return (
		<form
			className="s-reminder-form"
			onKeyDown={(e) => {
				if (e.key !== 'Escape') return;
				e.stopPropagation(); // leaves the box, not Settings
				onDone();
			}}
			onSubmit={(e) => {
				e.preventDefault();
				void api.renameWorkflow(workflow.workflow_id, name).then((reply: any) => (reply?.ok ? onDone() : setError(reply?.error || 'Yuna’s service refused that.')));
			}}
		>
			<input className="s-input" value={name} onChange={(e) => setName(e.target.value)} aria-label={`New name for ${workflow.name}`} aria-invalid={!!error} maxLength={60} autoFocus />
			<button className="h-btn is-tiny" type="submit" disabled={!name.trim()}>
				Save
			</button>
			<button className="h-btn is-tiny is-ghost" type="button" onClick={onDone}>
				Cancel
			</button>
			{error && (
				<span className="s-error s-small" role="alert">
					{error}
				</span>
			)}
		</form>
	);
}

/** What a workflow works with: a form's sites, or how many of Yuna's own steps. */
function workflowDetail({ body }: Workflow): string {
	if (body.permitted_domains?.length) return `sites: ${body.permitted_domains.join(', ')}`;
	return `${body.steps.length} step${body.steps.length === 1 ? '' : 's'}`;
}
function workflowAsks({ body }: Workflow): string {
	return (body.required_inputs ?? body.parameters?.filter((p) => p.ask).map((p) => p.label) ?? []).join(', ') || 'nothing';
}

export function Workflows() {
	const { status } = useYuna();
	const [items, setItems] = useState<Workflow[]>([]);
	const [armed, setArmed] = useState<string | null>(null);
	const [ran, setRan] = useState<string | null>(null);
	const [renaming, setRenaming] = useState<string | null>(null);
	const load = () => void api.workflows().then(setItems);
	useEffect(load, [status.connection]);
	return (
		<Group title="Saved workflows" note="Saved when you say “remember how you did that” after a form, or after Yuna opened, played or looked something up for you. They store the steps, never your profile values or passwords.">
			<div id="set-workflow-list">
				{items.length === 0 ? (
					<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see workflows.' : 'No saved workflows yet.'}</p>
				) : (
					<ul className="s-list">
						{items.map((wf) => renaming === wf.workflow_id ? (
							<li key={wf.workflow_id}>
								<RenameWorkflow workflow={wf} onDone={() => (setRenaming(null), load())} />
							</li>
						) : (
							<li key={wf.workflow_id}>
								<div className="s-list-main">
									<strong>{wf.name}</strong>
									<span className="s-muted s-small">
										Ran successfully {wf.success_count}× · last {relative(wf.last_success)} · {workflowDetail(wf)}
									</span>
									<span className="s-muted s-small">Asks you for: {workflowAsks(wf)}</span>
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
									<button className="h-btn is-tiny is-ghost" onClick={() => setRenaming(wf.workflow_id)} disabled={status.connection !== 'connected'}>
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
	const [audit, setAudit] = useState<AuditEntry[]>([]);
	const load = () => {
		void api.activity().then(setItems);
		void api.audit().then(setAudit);
	};
	useEffect(load, [status.connection, task?.status]);
	const card = cardForTask(task);
	const pending = card && (card.kind === 'question' || card.kind === 'approval') ? card : null;
	const actions: Actions = useMemo(
		() => ({
			stop: () => yuna.stopAll(),
			toggleMic: () => yuna.talk(),
		sleep: () => yuna.hideAssistant(),
			toggleExpand: () => undefined,
			hide: () => undefined,
			answer: (id, choice) => void yuna.answer(id, choice),
			approve: (id, approve) => void yuna.approve(id, approve),
			consent: (id, approve) => void yuna.consent(id, approve),
			confirm: (id, approve) => void yuna.confirm(id, approve),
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
			<Group title="Actions Yuna took" note="Every tool Yuna ran, its permission level (read, change or destructive) and the outcome. Only argument names are kept, plus values a tool marks as safe; never what you typed, paths or personal details.">
				<div id="set-audit">
					{audit.length === 0 ? (
						<p className="s-empty">{status.connection !== 'connected' ? 'Connect Yuna’s service to see actions.' : 'No actions yet.'}</p>
					) : (
						<ul className="s-list is-compact">
							{audit.map((entry) => (
								<li key={entry.audit_id}>
									<span className={`h-badge is-level-${entry.permission}`}>{entry.permission}</span>
									<span>
										<code>{entry.tool}</code>
										{entry.summary && entry.summary !== '-' ? <span className="s-muted s-small"> ({entry.summary})</span> : null}
									</span>
									<span className={`h-badge is-${entry.outcome === 'ok' ? 'completed' : entry.outcome}`}>{entry.outcome === 'ok' ? 'done' : entry.outcome}</span>
									<span className="s-muted s-small">{relative(entry.at)}</span>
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
					{settings.capsuleX !== null && (
						<button className="h-btn is-small is-ghost" onClick={() => void update({ capsuleX: null, capsuleY: null, capsuleAlign: 'center', edge: 'bottom' })}>
							Put it back
						</button>
					)}
					<Select label="Assistant position" value={settings.edge} onChange={(v) => void update({ edge: v })} options={[['bottom', 'Bottom of the screen'], ['top', 'Top'], ['left', 'Left'], ['right', 'Right']]} />
				</Row>
				<Row id="cursor-captions" label="Captions by the mouse" hint="What Yuna says also appears in a bubble next to your pointer.">
					<Toggle label="Captions by the mouse" checked={settings.cursorCaptions} onChange={(v) => void update({ cursorCaptions: v })} />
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
