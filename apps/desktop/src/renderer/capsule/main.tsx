import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Settings, Status, Task } from '../../shared/contracts';
import { type Actions, CapsuleView, CardView } from '../components/Capsule';
import { cardForTask, type CardModel, type Interaction, type View } from '../components/view';
import { AudioManager, LivePlayer, type Route } from '../lib/audio';
import { applyAppearance } from '../lib/appearance';
import { sounds } from '../lib/sounds';
import { Speaker } from '../lib/speech';
import { QuietBudget } from '../lib/speech-plan';
import '../styles/tokens.css';
import '../styles/capsule.css';
import '../styles/capsule-page.css';

const yuna = (window as any).yuna;
const BUSY_THRESHOLD_MS = 450; // the loading loop appears only for work that is actually taking a while
const BARS = 11; // levels kept; the waveform mirrors them into 21 pills

function App() {
	const [settings, setSettings] = useState<Settings | null>(null);
	const [status, setStatus] = useState<Status | null>(null);
	const [task, setTask] = useState<Task | null>(null);
	const [interaction, setInteraction] = useState<Interaction>('idle');
	const [levels, setLevels] = useState<number[]>(Array(BARS).fill(0));
	const [busy, setBusy] = useState<Map<string, { label: string; since: number }>>(new Map());
	const [busyLabel, setBusyLabel] = useState<string | null>(null);
	const [expanded, setExpanded] = useState(false);
	const [palette, setPalette] = useState(false);
	const [reply, setReply] = useState<string>('');
	const [consent, setConsent] = useState<Extract<CardModel, { kind: 'consent' }> | null>(null); // "send this to Gemini?" (Hybrid only)
	const [confirmCard, setConfirmCard] = useState<Extract<CardModel, { kind: 'confirm' }> | null>(null); // yes/no before a file, cart or clipboard action
	const [readingCard, setReadingCard] = useState<Extract<CardModel, { kind: 'reading' }> | null>(null);
	const [leaving, setLeaving] = useState(false);
	const [caption, setCaption] = useState('');
	const [transcript, setTranscript] = useState('');
	const [micOn, setMicOn] = useState(false);
	const [shown, setShown] = useState(false);
	const [localProblem, setLocalProblem] = useState<string>('');

	const settingsRef = useRef<Settings | null>(null);
	const statusRef = useRef<Status | null>(null);
	const taskRef = useRef<Task | null>(null);
	const levelRef = useRef(0);
	const followUp = useRef<number | null>(null);
	const hideTimer = useRef<number | null>(null);
	const hovering = useRef(false);
	const [mirroring, setMirroring] = useState(false);
	const mirror = useRef(false); // the home window is open: stream the real levels to it too
	// Reading aloud: a window of paragraphs from the agent, spoken one by one; the agent saves the position.
	const reading = useRef<{ docId: string; title: string; paragraphs: string[]; offset: number; index: number; total: number; paused: boolean } | null>(null);
	settingsRef.current = settings;
	statusRef.current = status;
	taskRef.current = task;

	const speaker = useMemo(() => {
		const made = new Speaker();
		made.synthesize = (text, voice, speed) => yuna.speak(text, voice, speed);
		return made;
	}, []);
	const livePlayer = useMemo(() => new LivePlayer(), []);
	const audio = useMemo(
		() =>
			new AudioManager({
				level: (rms) => (levelRef.current = rms),
				speechStart: () => {
					if (audio.route === 'wake') return;
					speaker.budget.heardUser();
					if (reading.current && !reading.current.paused) pauseReading(); // the owner talks over a reading: hold it there
					// Barge-in: the user gets the turn immediately, and no new browser action starts meanwhile.
					speaker.cancel();
					livePlayer.flush();
					yuna.command({ type: 'control', control: 'hold' });
					setInteraction('hearing');
					clearFollowUp();
				},
				utterance: (wav, route, _ms, overlap) => void onUtterance(wav, route, overlap),
				liveChunk: (chunk) => yuna.command({ type: 'live_audio', audio_b64: chunk }),
				error: (message) => {
					setLocalProblem(message);
					setMicOn(false);
					setInteraction('idle');
				},
			}),
		[],
	);

	// ---------- waveform from real amplitude (rAF; nothing animates in silence)
	useEffect(() => {
		if (!shown && !mirroring) return; // nothing on screen: no drawing at all (Yuna rests for hours)
		let frame = 0;
		let count = 0;
		let sentQuiet = false;
		const history: number[] = Array(BARS).fill(0);
		const tick = () => {
			// While Yuna talks, the bars follow what the speakers are actually playing (Gemini Live, or her own offline voice); otherwise the microphone.
			const source = livePlayer.playing ? livePlayer.level() : (speaker.level() ?? levelRef.current);
			const value = Math.min(1, Math.sqrt(source) * 3.2);
			history.push(value);
			history.shift();
			setLevels((previous) => (previous.every((v, i) => Math.abs(v - history[i]) < 0.02) ? previous : [...history]));
			// ~30 updates a second to the home window, and none at all while everything is silent.
			if (mirror.current && ++count % 2 === 0) {
				const quiet = history.every((v) => v < 0.01);
				if (!quiet || !sentQuiet) yuna.reportLevels(history.map((v) => Math.round(v * 1000) / 1000));
				sentQuiet = quiet;
			}
			frame = requestAnimationFrame(tick);
		};
		frame = requestAnimationFrame(tick);
		return () => cancelAnimationFrame(frame);
	}, [shown, mirroring]);

	// ---------- busy threshold
	useEffect(() => {
		if (!busy.size) return setBusyLabel(null);
		const timer = setInterval(() => {
			const now = performance.now();
			const longest = [...busy.values()].find((b) => now - b.since > BUSY_THRESHOLD_MS);
			setBusyLabel(longest ? longest.label : null);
		}, 100);
		return () => clearInterval(timer);
	}, [busy]);

	const show = useCallback(() => {
		if (statusRef.current?.asleep) return; // hidden until called: nothing pops up
		if (hideTimer.current) clearTimeout(hideTimer.current);
		setShown(true);
		yuna.show();
	}, []);

	// Back into the shadow: the stage sinks (blur, dark, small), then the window goes and the tiny logo returns.
	const sink = useCallback((delay: number) => {
		setLeaving(true);
		setTimeout(() => {
			setShown(false);
			setLeaving(false);
			setExpanded(false);
			setPalette(false);
			yuna.hide();
		}, delay);
	}, []);

	const scheduleHide = useCallback((ms: number) => {
		if (hideTimer.current) clearTimeout(hideTimer.current);
		hideTimer.current = window.setTimeout(() => {
			const current = taskRef.current;
			const waitingOnUser = current && ['needs_input', 'needs_approval', 'running', 'blocked', 'outcome_unknown'].includes(current.status);
			if (hovering.current || waitingOnUser || speaker.speaking || reading.current) return scheduleHide(2500);
			sink(240);
		}, ms);
	}, []);

	const idleMs = () => Math.max(2, settingsRef.current?.idleSeconds ?? 7) * 1000;

	// Live mode: words quoted from a page or the screen are never handed to Gemini, so this PC's own voice says them.
	// The live microphone sends silence meanwhile; speaking over it (or Stop) cancels the reading and reopens it.
	// One voice at a time: what Gemini says while a private line is being read waits for it, then plays.
	const privateLines = useRef(0);
	const heldLive = useRef<{ data: string; rate: number }[]>([]);
	const lastLive = useRef(0);
	const geminiTalking = () => livePlayer.playing || Date.now() - lastLive.current < 4000;
	function speakPrivately(text: string) {
		if (!text) return;
		livePlayer.flush();
		privateLines.current += 1;
		audio.sealed = true;
		speaker.read(text, (completed) => {
			privateLines.current -= 1;
			audio.sealed = privateLines.current > 0;
			if (privateLines.current > 0) return;
			const held = heldLive.current.splice(0);
			if (completed) for (const chunk of held) livePlayer.play(chunk.data, chunk.rate);
		});
	}

	// ---------- reading aloud (long-form speech the owner asked for; not cut by the quiet budget)
	function showReading() {
		const r = reading.current;
		setReadingCard(r ? { kind: 'reading', title: r.title, index: r.index, total: r.total, paused: r.paused } : null);
	}

	function readNext() {
		const r = reading.current;
		if (!r || r.paused) return;
		const local = r.index - r.offset;
		if (local < 0 || local >= r.paragraphs.length) return; // the agent sends the next part, or says it's the end
		const index = r.index;
		speaker.read(r.paragraphs[local], (completed) => {
			const current = reading.current;
			if (!current || current.docId !== r.docId) return;
			if (!completed) {
				if (!current.paused) {
					current.paused = true;
					void yuna.readingProgress(current.docId, index, 'interrupted');
					showReading();
				}
				return;
			}
			void yuna.readingProgress(current.docId, index, 'spoken');
			current.index = index + 1;
			showReading();
			readNext();
		});
	}

	function pauseReading() {
		const r = reading.current;
		if (!r) return;
		r.paused = true;
		speaker.cancel();
		showReading();
	}

	function clearFollowUp() {
		if (followUp.current) clearTimeout(followUp.current);
		followUp.current = null;
	}

	// ---------- microphone routing
	const liveMode = () => statusRef.current?.mode === 'gemini' && settingsRef.current?.voiceMode !== 'local-whisper';

	async function listen(start: { greet?: boolean; text?: string } = {}) {
		const s = settingsRef.current;
		if (statusRef.current?.micMuted) {
			setLocalProblem('The microphone is muted. Unmute it from the tray icon.');
			return;
		}
		try {
			await audio.open(s?.micDeviceId);
		} catch {
			return;
		}
		audio.sensitivity = s?.wakeSensitivity ?? 0.5;
		if (liveMode()) {
			// A session already open takes the text as a new turn; a new one starts with it (or a short greeting).
			yuna.command({ type: 'live_start', voice: s?.liveVoice || undefined, greet: !!start.greet, text: start.text || undefined });
			audio.setRoute('live');
		} else {
			audio.setRoute('command');
			if (start.text) yuna.command({ type: 'utterance', text: start.text, input_mode: 'voice' });
		}
		setMicOn(true);
		setInteraction('listening');
		setLocalProblem('');
	}

	async function stopListening() {
		clearFollowUp();
		if (audio.route === 'live') yuna.command({ type: 'live_stop' });
		setMicOn(false);
		setInteraction((i) => (i === 'speaking' ? i : 'idle'));
		if (settingsRef.current?.ambientWake) {
			audio.setRoute('wake'); // back to local-only wake detection
		} else await audio.close();
	}

	// ---------- push-to-talk (hold the shortcut): record until release, then one accurate transcript
	const pttResume = useRef<Route>('off');
	const pttStarting = useRef<Promise<void> | null>(null);
	const warming = useRef<Promise<void> | null>(null);

	function prepareMic() {
		warming.current = audio.open(settingsRef.current?.micDeviceId).catch(() => undefined);
	}

	function startPtt() {
		pttStarting.current = beginPtt();
		return pttStarting.current;
	}

	async function beginPtt() {
		speaker.cancel();
		speaker.budget.heardUser();
		if (reading.current && !reading.current.paused) pauseReading();
		livePlayer.flush(); // the user has the turn
		const opening = performance.now();
		try {
			if (warming.current) await warming.current;
			await audio.open(settingsRef.current?.micDeviceId);
		} catch (error) {
			yuna.diag(`ptt: microphone failed to open (${(error as DOMException)?.name ?? 'unknown'})`);
			return;
		}
		yuna.diag(`ptt: recording (mic ready in ${Math.round(performance.now() - opening)} ms)`);
		pttResume.current = audio.route === 'ptt' ? pttResume.current : audio.route;
		audio.setRoute('ptt');
		clearFollowUp();
		setMicOn(true);
		setInteraction('hearing');
		setLocalProblem('');
	}

	async function endPtt() {
		if (pttStarting.current) await pttStarting.current; // a quick release must not beat the microphone opening
		pttStarting.current = null;
		if (audio.route !== 'ptt') {
			yuna.diag(`ptt: release ignored (route ${audio.route})`);
			return;
		}
		const recording = audio.finishPtt();
		yuna.diag(recording ? `ptt: ${Math.round(recording.durationMs)} ms of audio` : 'ptt: nothing heard');
		const resume = pttResume.current;
		audio.setRoute(resume === 'live' || resume === 'command' || resume === 'wake' ? resume : 'off');
		if (resume === 'off' || resume === 'ptt') {
			if (settingsRef.current?.ambientWake) audio.setRoute('wake');
			else await audio.close();
			setMicOn(false);
		}
		if (!recording) {
			setInteraction('idle');
			setCaption("I didn't catch anything. Hold the shortcut while you speak.");
			scheduleHide(2500);
			return;
		}
		setInteraction('transcribing');
		const result = await yuna.voice('ptt', recording.wav);
		if (!result || result.error || !result.accepted) {
			setLocalProblem(result?.error || "I couldn't make that out. Try again a little closer to the mic.");
			setInteraction('idle');
			return;
		}
		setTranscript(result.text);
		if (result.mode === 'dictation' || result.mode === 'rewrite') setCaption(result.mode === 'dictation' ? 'Typing it…' : 'Rewriting…');
		setInteraction((audio.route as Route) === 'live' ? 'listening' : 'idle');
		console.debug(`ptt ${Math.round(recording.durationMs)} ms audio -> ${result.mode} (stt ${result.stt} ${result.stt_ms} ms, total ${result.total_ms} ms)`);
		scheduleHide(idleMs());
	}

	function hideNow() {
		void stopListening();
		if (hideTimer.current) clearTimeout(hideTimer.current);
		sink(200);
	}

	/** Hide: stop listening and talking, leave the screen, and keep only the on-PC wake word open. */
	function fallAsleep() {
		clearFollowUp();
		if (audio.route === 'live') yuna.command({ type: 'live_stop' });
		if (reading.current && !reading.current.paused) pauseReading();
		speaker.cancel();
		livePlayer.flush();
		heldLive.current = [];
		setMicOn(false);
		setInteraction('idle');
		setCaption('');
		if (hideTimer.current) clearTimeout(hideTimer.current);
		sink(200);
		audio.setRoute('off');
		void startAmbient(true);
	}

	// After Yuna answers she keeps listening for a follow-up for a while (Settings → Voice), then stops listening.
	// Silence only ends listening: it never answers a question or approves anything.
	function armFollowUp() {
		clearFollowUp();
		followUp.current = window.setTimeout(() => {
			const current = taskRef.current;
			if (current && ['needs_input', 'needs_approval'].includes(current.status)) return armFollowUp();
			void stopListening();
		}, Math.max(2, settingsRef.current?.followUpSeconds ?? 8) * 1000);
	}

	async function onUtterance(wav: ArrayBuffer, route: Route, overlap = 0) {
		if (route === 'wake') {
			await yuna.voice('wake', wav); // main activates Yuna when the phrase is heard
			return;
		}
		setInteraction('transcribing');
		const started = performance.now();
		const result = await yuna.voice('utterance', wav, { overlap }); // the agent drops Yuna's own voice coming back
		if (!result || result.error) {
			yuna.command({ type: 'control', control: 'release' });
			setLocalProblem(result?.error || "I couldn't hear that.");
		} else if (!result.accepted) {
			yuna.command({ type: 'control', control: 'release' });
		} else {
			setTranscript(result.text);
			console.debug(`utterance round trip ${Math.round(performance.now() - started)} ms (stt ${result.stt_ms} ms)`);
		}
		setInteraction(audio.active && audio.route === 'command' ? 'listening' : 'idle');
		armFollowUp();
	}

	// ---------- agent events
	useEffect(() => {
		const offs = [
			yuna.on.event((event: any) => {
				const payload = event.payload;
				switch (event.event_type) {
					case 'task_updated': {
						const next: Task | null = payload.task;
						const previous = taskRef.current;
						setTask(next);
						if (!next) break;
						speaker.setGeneration(next.execution_generation);
						if (previous?.status !== next.status) {
							if (['needs_input', 'needs_approval'].includes(next.status)) {
								sounds.attention();
								show();
								setExpanded(true);
								setPalette(false);
							} else if (next.status === 'completed') {
								sounds.done();
								show();
								setExpanded(true);
								scheduleHide(idleMs());
							} else if (['blocked', 'failed', 'outcome_unknown'].includes(next.status)) {
								sounds.error();
								show();
								setExpanded(true);
							} else if (next.status === 'running') {
								setPalette(false);
								setExpanded(false);
							} else if (next.status === 'cancelled') {
								setExpanded(false);
								scheduleHide(2500);
							}
						}
						break;
					}
					case 'say': {
						const current = taskRef.current;
						if (event.execution_generation != null && current && event.execution_generation < current.execution_generation) break;
						const s = settingsRef.current;
						if (statusRef.current?.asleep) break;
						if (s?.speech === 'voice' && !liveMode() && !geminiTalking()) speaker.say(payload.text, event.execution_generation);
						else if (s?.speech === 'voice' && payload.private) speakPrivately(String(payload.text ?? ''));
						if (s?.speech === 'screen-reader') announce(payload.text, payload.kind === 'error');
						setCaption(payload.text);
						if (!current || ['completed', 'cancelled'].includes(current.status) || payload.kind === 'info') {
							if (!current || current.status === 'completed' || current.status === 'cancelled') setReply(payload.text);
						}
						break;
					}
					case 'cloud_consent':
						if (payload.state === 'pending') {
							setConsent({ kind: 'consent', consentId: payload.consent_id, what: payload.kind === 'screenshot' || payload.kind === 'selected_text' ? payload.kind : 'page_text', summary: payload.summary, expiresAt: Date.now() + (payload.ttl_s ?? 60) * 1000 });
							sounds.attention();
							show();
							setExpanded(true);
						} else setConsent((current) => (current?.consentId === payload.consent_id ? null : current));
						break;
					case 'confirm':
						if (payload.state === 'pending') {
							setConfirmCard({ kind: 'confirm', confirmId: payload.confirm_id, title: payload.title, details: (payload.details ?? []).map((row: string[]) => [String(row[0]), String(row[1])] as [string, string]), danger: !!payload.danger, expiresAt: Date.now() + (payload.ttl_s ?? 120) * 1000 });
							sounds.attention();
							show();
							setExpanded(true);
						} else setConfirmCard((current) => (current?.confirmId === payload.confirm_id ? null : current));
						break;
					case 'reading': {
						const r = reading.current;
						if (payload.action === 'start') {
							if (r) {
								reading.current = null; // the old reading's callbacks see it's over and report nothing
								speaker.cancel();
							}
							reading.current = { docId: payload.doc_id, title: payload.title, paragraphs: payload.paragraphs ?? [], offset: payload.offset ?? 0, index: payload.index ?? 0, total: payload.total ?? 0, paused: false };
							if (settingsRef.current?.speechMuted) {
								reading.current.paused = true;
								setCaption('My voice is muted. Say “unmute”, then “continue reading”.');
							}
							show();
							setExpanded(true);
							showReading();
							readNext();
						} else if (!r || r.docId !== payload.doc_id) {
							break;
						} else if (payload.action === 'pause') pauseReading();
						else if (payload.action === 'resume' || payload.action === 'seek') {
							speaker.cancel();
							if (typeof payload.index === 'number') r.index = payload.index;
							r.paused = false;
							showReading();
							readNext();
						} else if (payload.action === 'stop') {
							reading.current = null;
							speaker.cancel();
							setReadingCard(null);
							scheduleHide(idleMs());
						}
						break;
					}
					case 'busy':
						setBusy((previous) => {
							const next = new Map(previous);
							if (payload.active) next.set(payload.id, { label: payload.label, since: performance.now() });
							else next.delete(payload.id);
							return next;
						});
						break;
					case 'notice':
						if (payload.kind === 'user_edit') setCaption(`Kept your edit to ${payload.label}.`);
						if (payload.kind === 'workflow_saved') setCaption(`Saved “${payload.name}”.`);
						break;
					case 'transcript':
						if (payload.role === 'user') setTranscript(payload.text);
						break;
					case 'live_audio':
						if (audio.route === 'ptt') break; // the user is holding to talk: Yuna doesn't talk over them
						if (statusRef.current?.asleep) break;
						if (settingsRef.current?.speechMuted) break; // "be quiet" covers Gemini Live's voice too
						lastLive.current = Date.now();
						if (privateLines.current > 0) {
							heldLive.current.push({ data: payload.pcm16_b64, rate: payload.rate });
							break;
						}
						if (reading.current && !reading.current.paused) pauseReading();
						else if (speaker.speaking) speaker.cancel(); // Gemini has started: the local voice gives way
						livePlayer.play(payload.pcm16_b64, payload.rate);
						break;
					case 'live_state':
						if (payload.state === 'interrupted') {
							livePlayer.flush();
							heldLive.current = [];
						}
						if (payload.state === 'turn_complete') setInteraction(audio.route === 'live' ? 'listening' : 'idle');
						break;
				}
			}),
			yuna.on.status((next: Status) => {
				if (next.micMuted && !statusRef.current?.micMuted) {
					void audio.close(); // muting from the tray releases the microphone at once
					setMicOn(false);
					setInteraction('idle');
				}
				const before = statusRef.current;
				statusRef.current = next;
				if (!next.micMuted && before?.micMuted && (next.asleep || settingsRef.current?.ambientWake)) void startAmbient(next.asleep);
				if (next.asleep && !before?.asleep) fallAsleep();
				// Woken without the wake word setting: the microphone opened only for her name, so it closes again.
				else if (!next.asleep && before?.asleep && !settingsRef.current?.ambientWake && audio.route === 'wake') void audio.close();
				setStatus(next);
			}),
			yuna.on.settings((next: Settings) => applySettings(next)),
			yuna.on.activated(({ source, listen: shouldListen, invisible, command }: { source: string; listen: boolean; invisible?: boolean; command?: string }) => {
				if (!invisible) show();
				sounds.activate();
				// Without Gemini Live her replies are spoken by her own offline voice: have it loaded before the first one.
				if (settingsRef.current?.localVoice !== 'windows' && !liveMode()) void yuna.localVoice(true);
				setReply('');
				if (source === 'ptt') {
					setPalette(false);
					setExpanded(false);
					void startPtt();
					return;
				}
				setPalette(!taskRef.current || ['completed', 'cancelled', 'failed'].includes(taskRef.current.status)); // the voice stage
				setExpanded(source !== 'wake'); // called by name, she comes as the small bar only: whatever you are looking at stays in view
				if (source === 'wake') {
					// "Hey Yuna, play Pearls by Sade": the command runs once, in the voice session. A bare "Hey Yuna" gets a hello.
					if (command) setTranscript(command);
					void listen(command ? { text: command } : { greet: true });
				} else if (shouldListen) void listen();
				armFollowUp();
			}),
			yuna.on.pttEnd(() => void endPtt()),
			yuna.on.mirror((on: boolean) => {
				mirror.current = !!on;
				setMirroring(!!on);
			}),
			yuna.on.pttPrepare(() => prepareMic()),
			yuna.on.dismiss(() => hideNow()),
			yuna.on.cancel(() => {
				speaker.cancel();
				livePlayer.flush();
				setCaption('Stopped.');
			}),
			// Stop: what's being said ends now. Yuna's voice is not muted by this.
			yuna.on.speechStop(() => {
				speaker.cancel();
				livePlayer.flush();
			}),
			yuna.on.power((state: string) => {
				if (state === 'suspend') void audio.close().then(() => setMicOn(false)); // release the mic on sleep
				if (state === 'resume' && (statusRef.current?.asleep || settingsRef.current?.ambientWake)) void startAmbient(statusRef.current?.asleep);
			}),
			yuna.on.localNotice((notice: { message: string }) => setLocalProblem(notice.message)),
		];
		livePlayer.onState = (playing) => {
			audio.outputActive = playing || speaker.speaking;
			if (playing) setInteraction('speaking');
		};
		speaker.onState = (speaking) => {
			audio.outputActive = speaking || livePlayer.playing;
			setInteraction((i) => (speaking ? 'speaking' : i === 'speaking' ? (audio.route === 'command' || audio.route === 'live' ? 'listening' : 'idle') : i));
		};

		void yuna.getSettings().then(applySettings);
		void yuna.getStatus().then(setStatus);
		return () => offs.forEach((off: () => void) => off());
	}, []);

	function applySettings(next: Settings) {
		const previous = settingsRef.current;
		settingsRef.current = next;
		setSettings(next);
		applyAppearance(next);
		speaker.enabled = next.speech === 'voice';
		speaker.setMuted(!!next.speechMuted);
		if (next.speechMuted) livePlayer.flush();
		if (next.quietAfterSeconds !== previous?.quietAfterSeconds) speaker.budget = new QuietBudget(Math.max(0, next.quietAfterSeconds ?? 45) * 1000);
		audio.endOfSpeechMs = next.endOfSpeechMs ?? 750;
		speaker.rate = next.speechRate;
		speaker.voiceName = next.voiceName;
		speaker.engine = next.localVoice ?? 'natural';
		speaker.naturalVoice = next.naturalVoice || 'af_bella';
		speaker.sinkId = next.speakerDeviceId;
		speaker.volume = next.volume;
		if (next.speakerDeviceId !== previous?.speakerDeviceId) {
			livePlayer.setSink(next.speakerDeviceId);
			sounds.setSink(next.speakerDeviceId);
		}
		sounds.enabled = next.sounds;
		sounds.volume = next.volume;
		livePlayer.volume = next.volume;
		audio.sensitivity = next.wakeSensitivity;
		if (next.ambientWake && !previous?.ambientWake) void startAmbient();
		if (!next.ambientWake && previous?.ambientWake && !statusRef.current?.asleep && audio.route === 'wake') void audio.close();
	}

	async function startAmbient(forName = false) {
		if (statusRef.current?.micMuted) return;
		try {
			await audio.open(settingsRef.current?.micDeviceId);
			if (audio.route === 'off' || (forName && statusRef.current?.asleep)) audio.setRoute('wake');
		} catch {
			/* error surfaced through the callback */
		}
	}

	// ---------- keyboard
	useEffect(() => {
		const onKey = (event: KeyboardEvent) => {
			if (event.key === 'Escape') {
				if (expanded) setExpanded(false);
				else {
					void stopListening();
					scheduleHide(0);
				}
			}
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	}, [expanded]);

	// ---------- click-through hit testing: only visible controls take the mouse
	useEffect(() => {
		let interactive = false;
		const onMove = (event: MouseEvent) => {
			const over = !!(event.target as Element | null)?.closest?.('.interactive');
			hovering.current = over;
			if (over !== interactive) {
				interactive = over;
				yuna.setInteractive(over);
			}
		};
		window.addEventListener('mousemove', onMove);
		return () => window.removeEventListener('mousemove', onMove);
	}, []);

	// Drag the bar anywhere; it stays there. The buttons in it keep working as buttons.
	useEffect(() => {
		let bar: Element | null = null;
		let from = { x: 0, y: 0 };
		let moving = false;
		const down = (event: PointerEvent) => {
			const target = event.target as Element;
			if (event.button !== 0 || target.closest('button, input, textarea, a')) return;
			bar = target.closest('.capsule');
			if (!bar) return;
			from = { x: event.screenX, y: event.screenY };
			bar.setPointerCapture(event.pointerId);
			yuna.capsuleDrag('start');
		};
		const move = (event: PointerEvent) => {
			if (!bar) return;
			if (!moving && Math.abs(event.screenX - from.x) + Math.abs(event.screenY - from.y) < 5) return;
			moving = true;
			document.documentElement.dataset.dragging = '';
			yuna.capsuleDrag('move');
		};
		const up = () => {
			if (bar && moving) {
				const { x, y, width, height } = bar.getBoundingClientRect();
				yuna.capsuleDrag('end', { x, y, width, height });
			}
			delete document.documentElement.dataset.dragging;
			bar = null;
			moving = false;
		};
		window.addEventListener('pointerdown', down);
		window.addEventListener('pointermove', move);
		window.addEventListener('pointerup', up);
		window.addEventListener('pointercancel', up);
		return () => {
			window.removeEventListener('pointerdown', down);
			window.removeEventListener('pointermove', move);
			window.removeEventListener('pointerup', up);
			window.removeEventListener('pointercancel', up);
		};
	}, []);

	// One assistant state for every surface: the home window mirrors exactly this.
	useEffect(() => {
		yuna.reportState({ interaction, micOn, busyLabel, caption, transcript, reply, shown });
	}, [interaction, micOn, busyLabel, caption, transcript, reply, shown]);

	useEffect(() => {
		if (caption) {
			const timer = setTimeout(() => setCaption(''), 4500);
			return () => clearTimeout(timer);
		}
	}, [caption]);

	const connection = status?.connection ?? 'connecting';
	const taskCard = cardForTask(task);
	let card: CardModel | null = consent ?? confirmCard ?? taskCard ?? readingCard;
	if (connection === 'offline' || connection === 'unauthorized') {
		card = { kind: 'problem', title: connection === 'offline' ? 'Offline' : 'Setup needed', message: status?.agentDetail || "I can't reach the Yuna service. Your page is untouched.", actions: ['retry', 'settings'] };
	} else if (localProblem) {
		card = { kind: 'problem', title: 'Heads up', message: localProblem, actions: ['settings'] };
	} else if (palette && (!task || ['completed', 'cancelled', 'failed'].includes(task.status))) {
		card = { kind: 'palette' }; // the voice stage shows Yuna's reply itself
	} else if (!taskCard && reply) {
		card = { kind: 'reply', text: reply };
	}

	const view: View = {
		interaction,
		task,
		label: '',
		levels,
		busyLabel: busyLabel ?? (interaction === 'transcribing' ? null : null),
		card,
		expanded,
		micOn,
		canStop: !!task && ['running', 'needs_input', 'needs_approval', 'paused'].includes(task.status) || interaction === 'speaking',
		connection,
		mode: status?.mode ?? 'local',
		caption,
		captionsOn: settings?.captions ?? true,
		transcript,
		reply,
		hotkey: status?.hotkey.accelerator ? status.hotkey.accelerator.replace('Control', 'Ctrl') : undefined,
	};

	const actions: Actions = {
		stop: () => {
			speaker.cancel();
			livePlayer.flush();
			yuna.command({ type: 'control', control: 'stop' });
		},
		toggleMic: () => void (micOn ? stopListening() : listen()),
		toggleExpand: () => setExpanded((e) => !e),
		hide: () => scheduleHide(0),
		sleep: () => yuna.sleep(),
		answer: (questionId, choice) => yuna.command({ type: 'answer', question_id: questionId, choice, input_mode: 'keyboard' }),
		approve: (approvalId, approve) => yuna.command({ type: 'approval', approval_id: approvalId, approve, input_mode: 'keyboard' }),
		confirm: (confirmId, approve) => {
			setConfirmCard(null);
			void yuna.command({ type: 'confirm', confirm_id: confirmId, approve });
		},
		consent: (consentId, approve) => {
			setConsent(null);
			void yuna.command({ type: 'cloud_consent', consent_id: consentId, approve });
		},
		submitText: (text) => {
			setReply('');
			setPalette(false);
			yuna.command({ type: 'utterance', text, input_mode: 'keyboard' });
		},
		continueTask: () => yuna.command({ type: 'control', control: 'continue' }),
		openBrowser: () => yuna.openBrowser(),
		openSettings: () => yuna.openSettings(),
		retry: () => location.reload(),
		say: (text) => yuna.command({ type: 'utterance', text, input_mode: 'keyboard' }),
	};

	if (!shown) return <div aria-live="polite" className="sr-only" id="announcer" />;
	return (
		<div className={`stage${leaving ? ' leaving' : ' arising'}`} data-edge={settings?.edge ?? 'bottom'} data-align={settings?.capsuleAlign ?? 'center'}>
			{view.captionsOn && caption && !(expanded && card) && <div className="caption interactive" role="status">{caption}</div>}
			{expanded && card && <CardView key={card.kind + ((card as any).questionId ?? (card as any).approvalId ?? (card as any).consentId ?? '')} card={card} view={view} actions={actions} />}
			{/* The voice stage carries its own mic, stop and status: showing the capsule under it too would be redundant. */}
			{!(expanded && card?.kind === 'palette') && <CapsuleView view={view} actions={actions} />}
			<div aria-live="polite" className="sr-only" id="announcer" />
		</div>
	);
}

function announce(text: string, urgent: boolean) {
	const region = document.getElementById('announcer');
	if (!region) return;
	region.setAttribute('aria-live', urgent ? 'assertive' : 'polite');
	region.textContent = '';
	setTimeout(() => (region.textContent = text), 30);
}

createRoot(document.getElementById('root')!).render(<App />);
