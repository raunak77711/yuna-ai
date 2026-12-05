import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { HighlightMessage } from '../../shared/contracts';
import { applyAppearance } from '../lib/appearance';
import '../styles/tokens.css';
import '../styles/overlay.css';

const yuna = (window as any).yuna;
// How long each kind of ring stays. Persistent rings still fade: if the page scrolls under them they'd be wrong.
const LIFETIME: Record<HighlightMessage['style'], number> = { focus: 1400, point: 6000, question: 9000, approval: 9000 };
const PAD = 5;

function Overlay() {
	const [message, setMessage] = useState<HighlightMessage | null>(null);
	const [leaving, setLeaving] = useState(false);
	const timers = useRef<number[]>([]);

	useEffect(() => {
		void yuna.getSettings().then(applyAppearance);
		const offSettings = yuna.on.settings(applyAppearance);
		const off = yuna.on.highlight((next: HighlightMessage | null) => {
			timers.current.forEach(clearTimeout);
			timers.current = [];
			if (!next) {
				setLeaving(true);
				timers.current.push(window.setTimeout(() => (setMessage(null), yuna.overlayIdle()), 260));
				return;
			}
			setLeaving(false);
			setMessage(next);
			timers.current.push(window.setTimeout(() => setLeaving(true), LIFETIME[next.style] ?? 2000));
			timers.current.push(window.setTimeout(() => (setMessage(null), yuna.overlayIdle()), (LIFETIME[next.style] ?? 2000) + 280));
		});
		return () => {
			off();
			offSettings();
		};
	}, []);

	if (!message) return null;
	const { rect, display, label, style } = message;
	const box = { left: rect.x - display.x - PAD, top: rect.y - display.y - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2 };
	const labelBelow = box.top < 40;
	return (
		<div className={`ring ring-${style} ${leaving ? 'leaving' : ''}`} style={{ transform: `translate(${box.left}px, ${box.top}px)`, width: box.width, height: box.height }} aria-hidden="true">
			{label && style !== 'focus' && <span className={`ring-label ${labelBelow ? 'below' : ''}`}>{label.replace(/[:*]\s*$/, '')}</span>}
		</div>
	);
}

createRoot(document.getElementById('root')!).render(<Overlay />);
