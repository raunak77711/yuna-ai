// Yuna's face: the supplied character logo (assets/brand/yuna-logo-source.jpg), on a soft cream coin. Never redrawn.
export function Mark({ size = 26, label }: { size?: number; label?: string }) {
	return <img className="mark" src={`${import.meta.env.BASE_URL}yuna-mark-128.png`} width={size} height={size} alt={label ?? ''} aria-hidden={label ? undefined : true} draggable={false} />;
}

// The logo's own four-point sparkle, as a vector so it can twinkle.
export function Sparkle({ size = 10, className = '' }: { size?: number; className?: string }) {
	return (
		<svg className={`sparkle ${className}`} width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
			<path d="M10 0c.6 5.2 3.6 8.6 10 10-6.4 1.4-9.4 4.8-10 10-.6-5.2-3.6-8.6-10-10C6.4 8.6 9.4 5.2 10 0z" fill="currentColor" />
		</svg>
	);
}

// Loading loop: Yuna's face bobs gently while her sparkle twinkles. Only rendered while real work is pending past a
// short threshold; reduced motion swaps it for a slow opacity pulse.
export function Wings({ size = 26, label = 'Working' }: { size?: number; label?: string }) {
	return (
		<span className="twinkle" style={{ width: size, height: size }} role="img" aria-label={label}>
			<img className="mark" src={`${import.meta.env.BASE_URL}yuna-mark-128.png`} width={size} height={size} alt="" draggable={false} />
			<Sparkle size={Math.max(7, Math.round(size * 0.32))} className="twinkle-a" />
			<Sparkle size={Math.max(5, Math.round(size * 0.2))} className="twinkle-b" />
		</span>
	);
}

function mirrored(levels: number[], envelope: number): number[] {
	const n = levels.length;
	return Array.from({ length: n * 2 - 1 }, (_, i) => {
		const distance = Math.abs(i - (n - 1));
		const level = levels[n - 1 - distance] ?? 0;
		return Math.max(0.1, Math.min(1, level * (1 - envelope * (distance / n))));
	});
}

// Small capsule waveform: glowing pills, newest level in the centre, mirrored outwards (flat dots in silence).
export function Waveform({ levels, label, speaking = false }: { levels: number[]; label: string; speaking?: boolean }) {
	return (
		<span className={`waveform ${speaking ? 'speaking' : ''}`} aria-hidden="true" title={label}>
			{mirrored(levels, 0.45).map((scale, index) => (
				<span key={index} className="bar" style={{ transform: `scaleY(${scale})` }} />
			))}
		</span>
	);
}

// The big voice visual: each pill glows from real amplitude, with a faint taller "ghost" pill behind it.
export function VoiceWave({ levels, speaking }: { levels: number[]; speaking: boolean }) {
	const recent = levels.slice(-5);
	const bars = mirrored(recent, 0.55);
	return (
		<div className={`voicewave ${speaking ? 'speaking' : ''}`} aria-hidden="true">
			{bars.map((scale, index) => {
				const centre = 1 - Math.abs(index - (bars.length - 1) / 2) / bars.length;
				return (
					<span key={index} className="vw-slot" style={{ ['--ghost' as string]: String(0.45 + centre * 0.55) }}>
						<span className="vw-ghost" />
						<span className="vw-pill" style={{ transform: `scaleY(${0.22 + scale * 0.78})`, opacity: 0.45 + scale * 0.55 }} />
					</span>
				);
			})}
		</div>
	);
}

// Thinking: a glass pill with an iridescent band drifting inside it.
export function GlassOrb({ label = 'Thinking' }: { label?: string }) {
	return (
		<div className="glassorb" role="img" aria-label={label}>
			<span className="go-band" />
			<span className="go-band go-band-2" />
			<span className="go-shine" />
		</div>
	);
}

// Small thinking halo behind the capsule face.
export function Orb() {
	return <span className="orb" aria-hidden="true" />;
}

// Working on something that takes a moment: a ring of radial lines around the face.
export function Ring() {
	const lines = Array.from({ length: 24 }, (_, i) => i);
	return (
		<svg className="ring" viewBox="0 0 44 44" aria-hidden="true">
			{lines.map((i) => {
				const angle = (i / lines.length) * Math.PI * 2;
				const [x1, y1, x2, y2] = [22 + Math.cos(angle) * 18, 22 + Math.sin(angle) * 18, 22 + Math.cos(angle) * 21, 22 + Math.sin(angle) * 21];
				return <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} opacity={0.15 + 0.85 * (i / lines.length) ** 3} />;
			})}
		</svg>
	);
}
