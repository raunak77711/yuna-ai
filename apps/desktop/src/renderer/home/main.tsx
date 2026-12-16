// Yuna's home: the product introduction, a live control centre and the settings, in one window. The floating
// assistant stays a separate, lightweight window; both show the same state, kept by the main process.
import { AnimatePresence, MotionConfig } from 'motion/react';
import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import '../styles/tokens.css';
import '../styles/capsule.css';
import '../styles/home.css';
import '../styles/home-settings.css';
import { Nav } from './Nav';
import { Capabilities } from './sections/Capabilities';
import { Conversation } from './sections/Conversation';
import { Demo } from './sections/Demo';
import { Hero } from './sections/Hero';
import { LiveControl } from './sections/LiveControl';
import { Privacy } from './sections/Privacy';
import { WhatsNew } from './sections/WhatsNew';
import { ShortcutSection } from './sections/Shortcut';
import { StartupStrip } from './StartupStrip';
import { TAB_ALIASES, TABS, type TabId } from './settings/index';
import { REPO_URL, webDemo, yuna } from './service';
import { useYuna, YunaProvider } from './store';
import { Mark, scrollToId } from './ui';

const loadSettings = () => import('./settings/Settings');
const SettingsSheet = lazy(loadSettings);

const PAGE_SECTIONS = new Set(['overview', 'capabilities', 'new', 'activity', 'demo', 'shortcut', 'voice-section', 'privacy']);

function toTab(value: string): TabId | null {
	if (TABS.some((t) => t.id === value)) return value as TabId;
	return TAB_ALIASES[value] ?? null;
}

function Home() {
	const { settings } = useYuna();
	const [sheet, setSheet] = useState<TabId | null>(null);
	const [systemDark, setSystemDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches);
	useEffect(() => {
		const query = matchMedia('(prefers-color-scheme: dark)');
		const on = () => setSystemDark(query.matches);
		query.addEventListener('change', on);
		return () => query.removeEventListener('change', on);
	}, []);
	const theme: 'dark' | 'light' = settings.theme === 'system' ? (systemDark ? 'dark' : 'light') : settings.theme;
	useEffect(() => {
		document.documentElement.dataset.homeTheme = theme;
	}, [theme]);

	// Deep links: the tray ("Settings…", "Activity…"), a second launch with --settings=tab, or #tab in the URL.
	const route = useCallback((target: string) => {
		if (!target) return;
		if (target === 'activity-page' || PAGE_SECTIONS.has(target)) {
			setSheet(null);
			setTimeout(() => scrollToId(target), 50);
			return;
		}
		const tab = toTab(target);
		if (tab) setSheet(tab);
	}, []);
	useEffect(() => {
		route(decodeURIComponent(location.hash.slice(1)));
		const off = yuna.on.settingsTab((t) => route(String(t)));
		// Warm the settings module while the page is idle, so the sheet opens instantly.
		const idle = setTimeout(() => void loadSettings(), 1500);
		return () => {
			off();
			clearTimeout(idle);
		};
	}, [route]);

	const openSettings = (tab?: string) => setSheet(toTab(tab ?? '') ?? 'general');
	const reducedMotion = settings.reducedMotion === 'on' ? 'always' : settings.reducedMotion === 'off' ? 'never' : 'user';

	return (
		<MotionConfig reducedMotion={reducedMotion}>
			<a className="h-skip" href="#activity" onClick={(e) => (e.preventDefault(), scrollToId('activity'))}>
				Skip to live activity
			</a>
			<div className="h-app" inert={sheet !== null}>
				{webDemo && <WebDemoBanner />}
				<Nav onSettings={openSettings} />
				{!webDemo && <StartupStrip openSettings={openSettings} />}
				<main>
					<Hero theme={theme} />
					<Demo theme={theme} />
					<Capabilities />
					<WhatsNew />
					<ShortcutSection onSettings={openSettings} />
					<Conversation />
					<Privacy onSettings={openSettings} />
					<LiveControl onSettings={openSettings} theme={theme} />
				</main>
				<footer className="h-footer">
					<div className="h-footer-brand">
						<Mark size={22} />
						<span>Yuna AI · Your computer. Just ask.</span>
					</div>
					<nav className="h-footer-links" aria-label="Settings shortcuts">
						{(['general', 'voice', 'permissions', 'memory', 'diagnostics', 'about'] as const).map((id) => (
							<button key={id} className="h-link" onClick={() => openSettings(id)}>
								{TABS.find((t) => t.id === id)!.label}
							</button>
						))}
					</nav>
				</footer>
			</div>
			<AnimatePresence>
				{sheet && (
					<Suspense fallback={null}>
						<SettingsSheet key="settings" tab={sheet} onTab={setSheet} onClose={() => setSheet(null)} />
					</Suspense>
				)}
			</AnimatePresence>
		</MotionConfig>
	);
}

/** Shown only on the public website (no desktop shell): what this page is, and what it is not. */
function WebDemoBanner() {
	return (
		<aside className="h-demo-banner" role="note" aria-label="About this page">
			<span className="h-demo-banner-tag">Web demo</span>
			<span>
				You’re looking at Yuna’s interface in a browser. Nothing here listens, connects to an AI service or touches your computer. Talking to Yuna, live activity, memory and computer control run only in the Yuna desktop app for Windows.
			</span>
			<a className="h-link" href={REPO_URL} target="_blank" rel="noopener noreferrer">
				Get the desktop app
			</a>
		</aside>
	);
}

createRoot(document.getElementById('root')!).render(
	<YunaProvider>
		<Home />
	</YunaProvider>,
);
