import { Settings2 } from 'lucide-react';
import { motion } from 'motion/react';
import { useEffect, useState } from 'react';
import { webDemo, yuna } from './service';
import { useYuna } from './store';
import { Mark, scrollToId, spring } from './ui';

const LINKS = [
	['overview', 'Overview'],
	['capabilities', 'Capabilities'],
	['new', 'What’s new'],
	['activity', 'Activity'],
] as const;

export function Nav({ onSettings }: { onSettings: (tab?: string) => void }) {
	const { status } = useYuna();
	const [active, setActive] = useState<string>('overview');

	useEffect(() => {
		const sections = LINKS.map(([id]) => document.getElementById(id)).filter(Boolean) as HTMLElement[];
		const observer = new IntersectionObserver(
			(entries) => {
				const top = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
				if (top) setActive(top.target.id);
			},
			{ rootMargin: '-45% 0px -50% 0px' },
		);
		sections.forEach((s) => observer.observe(s));
		return () => observer.disconnect();
	}, []);

	const connected = status.connection === 'connected';
	const live = connected ? (status.mode === 'gemini' ? 'Live · Gemini' : 'Live · Local mode') : status.connection === 'connecting' ? 'Connecting…' : status.connection === 'unauthorized' ? 'Needs setup' : webDemo ? 'Web demo · not live' : 'Offline';
	return (
		<header className="h-nav">
			<button className="h-nav-brand" onClick={() => scrollToId('overview')} aria-label="Yuna, back to the top">
				<Mark size={26} />
				<span className="h-wordmark">Yuna</span>
			</button>
			<nav className="h-nav-links" aria-label="Sections">
				{LINKS.map(([id, label]) => (
					<button key={id} className={`h-nav-link ${active === id ? 'is-active' : ''}`} aria-current={active === id ? 'true' : undefined} onClick={() => scrollToId(id)}>
						{active === id && <motion.span layoutId="nav-pill" className="h-nav-pill" transition={spring} />}
						<span>{label}</span>
					</button>
				))}
			</nav>
			<div className="h-nav-right">
				<button className={`h-live ${connected ? 'is-on' : status.connection === 'connecting' ? 'is-wait' : 'is-off'}`} onClick={() => onSettings('diagnostics')} title={status.agentDetail || live}>
					<span className="h-live-dot" aria-hidden="true" />
					<span className="h-live-text">{live}</span>
				</button>
				<button className="h-icon-btn" onClick={() => onSettings()} aria-label="Settings" title="Settings">
					<Settings2 size={17} strokeWidth={1.6} />
				</button>
				<motion.button className="h-btn is-primary is-small" whileTap={{ scale: 0.96 }} transition={spring} onClick={() => yuna.talk()} disabled={!yuna.connected} title={yuna.connected ? undefined : 'Available in the Yuna desktop app'}>
					Talk to Yuna
				</motion.button>
			</div>
		</header>
	);
}
