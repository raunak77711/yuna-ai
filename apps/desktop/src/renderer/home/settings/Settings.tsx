// The integrated settings sheet: slides in from the right over the home page (full screen in small windows), with a
// persistent section sidebar and search across every setting. Loaded lazily; Escape or the backdrop closes it.
import { Search, X } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { dur, ease, spring } from '../ui';
import { SETTINGS_INDEX, TAB_ALIASES, TABS, type TabId } from './index';
import { About, ActivityPanel, Ai, Appearance, DiagnosticsPanel, General, Memory, Permissions, Profile, Reminders, Voice, Workflows } from './panels';
import { TodayPanel } from './today';

export function normaliseTab(tab: string | undefined): TabId {
	if (!tab) return 'general';
	if (TABS.some((t) => t.id === tab)) return tab as TabId;
	return TAB_ALIASES[tab] ?? 'general';
}

export default function SettingsSheet({ tab, onTab, onClose }: { tab: TabId; onTab: (tab: TabId) => void; onClose: () => void }) {
	const reduce = !!useReducedMotion();
	const [query, setQuery] = useState('');
	const [flash, setFlash] = useState<string | null>(null);
	const panel = useRef<HTMLDivElement>(null);
	const content = useRef<HTMLDivElement>(null);
	const searchBox = useRef<HTMLInputElement>(null);

	const results = useMemo(() => {
		const q = query.trim().toLowerCase();
		if (!q) return [];
		return SETTINGS_INDEX.filter((s) => `${s.label} ${s.words ?? ''} ${TABS.find((t) => t.id === s.tab)!.label}`.toLowerCase().includes(q));
	}, [query]);

	// Focus: into the sheet on open, trapped while open, back to where it was on close.
	useEffect(() => {
		const before = document.activeElement as HTMLElement | null;
		requestAnimationFrame(() => panel.current?.querySelector<HTMLElement>('[data-autofocus]')?.focus());
		return () => before?.focus?.();
	}, []);
	useEffect(() => {
		const onKey = (event: KeyboardEvent) => {
			if (event.key === 'Escape') {
				event.preventDefault();
				if (query) setQuery('');
				else onClose();
			}
			if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'f') {
				event.preventDefault();
				searchBox.current?.focus();
			}
			if (event.key === 'Tab' && panel.current) {
				const focusable = [...panel.current.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex="0"], summary, a[href]')].filter((el) => el.offsetParent !== null);
				if (!focusable.length) return;
				const first = focusable[0];
				const last = focusable[focusable.length - 1];
				if (event.shiftKey && document.activeElement === first) {
					event.preventDefault();
					last.focus();
				} else if (!event.shiftKey && document.activeElement === last) {
					event.preventDefault();
					first.focus();
				}
			}
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	}, [query, onClose]);

	useEffect(() => {
		content.current?.scrollTo({ top: 0 });
	}, [tab]);

	const jump = (target: (typeof SETTINGS_INDEX)[number]) => {
		setQuery('');
		onTab(target.tab);
		setTimeout(() => {
			const row = document.getElementById(`set-${target.id}`);
			row?.scrollIntoView({ block: 'center', behavior: reduce ? 'auto' : 'smooth' });
			row?.querySelector<HTMLElement>('button, input, select')?.focus({ preventScroll: true });
			setFlash(target.id);
			setTimeout(() => setFlash(null), 1400);
		}, 80);
	};

	const current = TABS.find((t) => t.id === tab)!;
	return (
		<motion.div className="s-layer" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: dur.base, ease }}>
			<div className="s-backdrop" onClick={onClose} aria-hidden="true" />
			<motion.div
				ref={panel}
				className="s-sheet"
				role="dialog"
				aria-modal="true"
				aria-labelledby="settings-title"
				initial={reduce ? { opacity: 0 } : { x: '6%', opacity: 0 }}
				animate={{ x: 0, opacity: 1 }}
				exit={reduce ? { opacity: 0 } : { x: '5%', opacity: 0 }}
				transition={reduce ? { duration: dur.fast } : { ...spring, stiffness: 320, damping: 34 }}
			>
				<header className="s-head">
					<h2 id="settings-title">Settings</h2>
					<label className="s-search is-main">
						<Search size={15} aria-hidden="true" />
						<input ref={searchBox} data-autofocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search settings" aria-label="Search settings" aria-controls="settings-content" />
						<kbd className="h-kbd is-mini">Ctrl F</kbd>
					</label>
					<button className="h-icon-btn" onClick={onClose} aria-label="Close settings" title="Close (Esc)">
						<X size={18} strokeWidth={1.6} />
					</button>
				</header>
				<div className="s-body">
					<nav className="s-side" aria-label="Settings sections">
						{TABS.map((t) => (
							<button key={t.id} className={`s-side-item ${tab === t.id && !query ? 'is-active' : ''}`} aria-current={tab === t.id ? 'page' : undefined} onClick={() => (setQuery(''), onTab(t.id))}>
								{tab === t.id && !query && <motion.span layoutId="settings-side" className="s-side-pill" transition={spring} />}
								<t.icon size={16} strokeWidth={1.6} aria-hidden="true" />
								<span>{t.label}</span>
							</button>
						))}
					</nav>
					<div ref={content} id="settings-content" className={`s-content ${flash ? `flash-${flash}` : ''}`} tabIndex={-1}>
						<AnimatePresence mode="wait" initial={false}>
							<motion.div key={query ? 'search' : tab} initial={{ opacity: 0, y: reduce ? 0 : 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: dur.fast + 0.04, ease }}>
								{query ? (
									<section aria-live="polite">
										<h2 className="s-title">Results</h2>
										{results.length === 0 ? (
											<p className="s-empty">No setting matches “{query}”.</p>
										) : (
											<ul className="s-results-list">
												{results.map((r) => (
													<li key={r.id}>
														<button onClick={() => jump(r)}>
															<span>{r.label}</span>
															<span className="s-muted s-small">{TABS.find((t) => t.id === r.tab)!.label}</span>
														</button>
													</li>
												))}
											</ul>
										)}
									</section>
								) : (
									<section>
										<h2 className="s-title">{current.label}</h2>
										{tab === 'general' && <General openTab={(t) => onTab(normaliseTab(t))} />}
										{tab === 'voice' && <Voice />}
										{tab === 'ai' && <Ai />}
										{tab === 'permissions' && <Permissions />}
										{tab === 'profile' && <Profile />}
										{tab === 'memory' && <Memory />}
										{tab === 'today' && <TodayPanel />}
										{tab === 'reminders' && <Reminders />}
										{tab === 'workflows' && <Workflows />}
										{tab === 'activity' && <ActivityPanel />}
										{tab === 'appearance' && <Appearance />}
										{tab === 'diagnostics' && <DiagnosticsPanel />}
										{tab === 'about' && <About />}
									</section>
								)}
							</motion.div>
						</AnimatePresence>
						{flash && <style>{`#set-${CSS.escape(flash)} { animation: s-flash 1.4s ease both; }`}</style>}
					</div>
				</div>
			</motion.div>
		</motion.div>
	);
}
