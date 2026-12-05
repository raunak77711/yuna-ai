// The tiny floating logo: Yuna's resting presence. It never takes keyboard focus; drag it anywhere, click to talk.
import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { OrbLook } from '../../shared/orb';
import '../styles/orb.css';

const yuna = (window as any).yuna;

function Orb() {
	const [look, setLook] = useState<OrbLook>({ state: 'idle', mic: 'off', voiceMuted: false, label: 'Yuna' });
	const [leaving, setLeaving] = useState(false);
	const drag = useRef<{ x: number; y: number; moved: boolean } | null>(null);

	useEffect(() => {
		const offs = [yuna.on.orb((next: OrbLook) => setLook(next)), yuna.on.orbLeave((on: boolean) => setLeaving(!!on))];
		void yuna.orbReady();
		return () => offs.forEach((off: () => void) => off());
	}, []);

	const down = (event: React.PointerEvent) => {
		(event.target as Element).setPointerCapture(event.pointerId);
		drag.current = { x: event.screenX, y: event.screenY, moved: false };
		yuna.orbDrag('start', event.screenX, event.screenY);
	};
	const move = (event: React.PointerEvent) => {
		const d = drag.current;
		if (!d) return;
		if (Math.abs(event.screenX - d.x) + Math.abs(event.screenY - d.y) > 4) d.moved = true;
		if (d.moved) yuna.orbDrag('move', event.screenX, event.screenY);
	};
	const up = (event: React.PointerEvent) => {
		const d = drag.current;
		drag.current = null;
		if (!d) return;
		if (d.moved) yuna.orbDrag('end', event.screenX, event.screenY);
		else yuna.orbClick();
	};

	return (
		<button
			type="button"
			className={`orb${leaving ? ' leaving' : ''}`}
			data-state={look.state}
			data-mic={look.mic}
			aria-label={`${look.label}. Click to talk to Yuna.`}
			title={look.label}
			onPointerDown={down}
			onPointerMove={move}
			onPointerUp={up}
			onKeyDown={(event) => (event.key === 'Enter' || event.key === ' ') && yuna.orbClick()}
		>
			<span className="ring" aria-hidden="true" />
			<img src="./yuna-mark-64.png" alt="" draggable={false} />
			{look.mic !== 'off' && <span className="mic" aria-hidden="true" />}
			{look.voiceMuted && <span className="hush" aria-hidden="true">×</span>}
		</button>
	);
}

createRoot(document.getElementById('root')!).render(<Orb />);
