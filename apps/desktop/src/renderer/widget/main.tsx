// The today widget: small, movable by its top, gone when told. It only shows and ticks off what the agent keeps.
import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Settings, Today } from '../../shared/contracts';
import { TodayView } from '../components/Today';
import { applyAppearance } from '../lib/appearance';
import '../styles/tokens.css';
import '../styles/today.css';
import '../styles/widget.css';

const yuna = (window as any).yuna;

function Widget() {
	const [today, setToday] = useState<Today | null>(null);
	const [settings, setSettings] = useState<Settings | null>(null);
	const card = useRef<HTMLElement>(null);

	useEffect(() => {
		const read = () => void yuna.today().then((t: Today | null) => t && setToday(t));
		const apply = (next: Settings) => (setSettings(next), applyAppearance(next));
		void yuna.getSettings().then(apply);
		read();
		const offs = [yuna.on.today(setToday), yuna.on.todayRefresh(read), yuna.on.settings(apply)];
		return () => offs.forEach((off: () => void) => off());
	}, []);

	// The window is exactly as tall as the card, so it never covers more of the screen than it uses.
	useEffect(() => {
		const measure = new ResizeObserver(() => card.current && yuna.widgetSize(card.current.offsetHeight + 8));
		if (card.current) measure.observe(card.current);
		return () => measure.disconnect();
	}, []);

	const act = (op: string, id = '', text = '') => void yuna.agent('POST', '/v1/organizer', { op, id, text });
	return (
		<section className="wd" ref={card} aria-label="Today">
			<header className="wd-top">
				<h1>{new Date().toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' })}</h1>
				<button aria-pressed={!!settings?.widgetOnTop} onClick={() => yuna.widgetPin(!settings?.widgetOnTop)} aria-label="Keep in front of other windows" title={settings?.widgetOnTop ? 'In front of other windows. Click to let them cover it.' : 'Keep in front of other windows'}>
					<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 2h4l-.4 4.2 2.2 2.3H4.2l2.2-2.3zM8 8.5V14" fill={settings?.widgetOnTop ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round" /></svg>
				</button>
				<button onClick={() => yuna.widgetClose()} aria-label="Hide the widget" title="Hide (say “show my widget” to bring it back)">
					<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
				</button>
			</header>
			{today ? <TodayView today={today} act={act} /> : <p className="td-empty">Waiting for Yuna to start…</p>}
		</section>
	);
}

createRoot(document.getElementById('root')!).render(<Widget />);
