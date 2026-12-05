import { Cloud, Eye, HardDrive, ListChecks, Lock, Mic, OctagonX, ShieldCheck } from 'lucide-react';
import { CardView } from '../../components/Capsule';
import { approvalCard, mockView, noActions } from '../mock';
import { useYuna } from '../store';
import { Reveal, SectionHead } from '../ui';

// Where things happen, stated precisely. Gemini is a cloud service; when it's connected, conversation, reasoning,
// push-to-talk transcription and screen looks go to Google. Everything in the left column stays on this computer.
const LOCAL = [
	['“Hey Yuna” detection', 'Whisper on this computer. Nothing is sent until the phrase is heard.'],
	['Local-mode speech', 'Whisper transcribes commands on this computer when Gemini is off.'],
	['Profile and memory', 'Encrypted (AES-GCM) in Yuna’s service on this computer.'],
	['Windows actions', 'A typed helper on this computer. No shell, no arbitrary commands.'],
	['The Yuna browser', 'A separate Chrome profile. Your own profile and cookies are never touched.'],
];
const CLOUD = [
	['Conversation and voice', 'Gemini Live, when you talk to Yuna with Gemini connected.'],
	['Planning', 'Requests the local router can’t handle are planned by Gemini.'],
	['Push-to-talk transcription', 'Your recording goes to Gemini first for accuracy; Nepali may get a second check.'],
	['Screen looks', 'A screenshot, only when you ask Yuna to find something on screen.'],
	['Weather, currency, encyclopedia', 'Your question goes to Open-Meteo, Frankfurter / Currency-api or Wikipedia.'],
];

export function Privacy({ onSettings }: { onSettings: (tab?: string) => void }) {
	const { status, assistant, settings } = useYuna();
	const mic = status.micMuted ? 'Muted' : assistant.micOn ? 'Open: Yuna is listening' : settings.ambientWake ? 'Listening only for “Hey Yuna”, on this computer' : 'Closed';
	return (
		<section id="privacy" className="h-section" aria-labelledby="privacy-title">
			<SectionHead label="Privacy & control" title={<span id="privacy-title">Your computer stays yours.</span>} lede="Yuna asks before anything consequential, stops the moment you say so, and shows you what she did." />
			<div className="h-privacy-grid">
				<Reveal className="h-pcard">
					<Mic size={18} strokeWidth={1.5} aria-hidden="true" />
					<h3>Microphone status, always visible</h3>
					<p className="h-muted">Right now: <strong className="h-strong">{mic}</strong>. The tray icon shows it too, and Mute closes the microphone at once.</p>
				</Reveal>
				<Reveal className="h-pcard" delay={0.05}>
					<ShieldCheck size={18} strokeWidth={1.5} aria-hidden="true" />
					<h3>Permissions you control</h3>
					<p className="h-muted">
						Windows actions, file access and screen looks can each be switched off. The shell refuses them, whatever the agent asks.{' '}
						<button className="h-link" onClick={() => onSettings('permissions')}>
							Permissions
						</button>
					</p>
				</Reveal>
				<Reveal className="h-pcard is-wide" delay={0.1}>
					<div>
						<ListChecks size={18} strokeWidth={1.5} aria-hidden="true" />
						<h3>Approval before anything consequential</h3>
						<p className="h-muted">Submitting, paying or ticking a declaration always waits for you. An approval covers exactly the values shown, on that page, for 120 seconds. Text on a web page can never approve anything.</p>
					</div>
					<div className="h-real-card" inert>
						<CardView card={approvalCard} view={mockView({})} actions={noActions} />
					</div>
				</Reveal>
				<Reveal className="h-pcard">
					<OctagonX size={18} strokeWidth={1.5} aria-hidden="true" />
					<h3>Stop means stop</h3>
					<p className="h-muted">Say “stop” or “रोक”, press Stop, or use the tray. Nothing more is sent to the page after it.</p>
				</Reveal>
				<Reveal className="h-pcard" delay={0.05}>
					<Lock size={18} strokeWidth={1.5} aria-hidden="true" />
					<h3>Memory you manage</h3>
					<p className="h-muted">
						Only what you ask Yuna to remember, encrypted, listed and deletable.{' '}
						<button className="h-link" onClick={() => onSettings('memory')}>
							Memory
						</button>
					</p>
				</Reveal>
				<Reveal className="h-pcard" delay={0.1}>
					<Eye size={18} strokeWidth={1.5} aria-hidden="true" />
					<h3>Activity you can see</h3>
					<p className="h-muted">
						Every task’s outcome, with evidence. No audio, screenshots or page contents are kept.{' '}
						<button className="h-link" onClick={() => onSettings('activity')}>
							Activity
						</button>
					</p>
				</Reveal>
			</div>

			<Reveal className="h-where">
				<div className="h-where-col">
					<p className="h-label">
						<HardDrive size={14} aria-hidden="true" /> On this computer
					</p>
					<dl>
						{LOCAL.map(([k, v]) => (
							<div key={k}>
								<dt>{k}</dt>
								<dd>{v}</dd>
							</div>
						))}
					</dl>
				</div>
				<div className="h-where-col is-cloud">
					<p className="h-label">
						<Cloud size={14} aria-hidden="true" /> Sent to cloud services
					</p>
					<dl>
						{CLOUD.map(([k, v]) => (
							<div key={k}>
								<dt>{k}</dt>
								<dd>{v}</dd>
							</div>
						))}
					</dl>
					<p className="h-muted h-small">Gemini is {status.connection === 'connected' && status.mode === 'gemini' ? 'connected now.' : 'not connected now: Yuna is in local mode.'} Your Gemini keys stay inside Yuna’s service and never reach this window.</p>
				</div>
			</Reveal>
		</section>
	);
}
