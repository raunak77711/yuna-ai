// Shared building blocks for the home window: motion tokens, reveals, labels, keycaps, the brand mark.
import { motion, type Transition, useReducedMotion } from 'motion/react';
import type { ReactNode } from 'react';
import type { Phase } from './store';

// ---- motion tokens: one easing family, four durations, one spring. Transform and opacity only.
export const ease = [0.22, 1, 0.36, 1] as const; // decisive start, long soft landing
export const easeInOut = [0.65, 0, 0.35, 1] as const;
export const dur = { fast: 0.18, base: 0.32, slow: 0.6, story: 0.9 } as const;
export const spring: Transition = { type: 'spring', stiffness: 420, damping: 34, mass: 0.8 };
export const softSpring: Transition = { type: 'spring', stiffness: 180, damping: 26 };

/** Fades and lifts its children into place the first time they scroll into view. */
export function Reveal({ children, delay = 0, y = 24, className, as = 'div' }: { children: ReactNode; delay?: number; y?: number; className?: string; as?: 'div' | 'li' | 'section' | 'p' | 'h2' }) {
	const reduce = useReducedMotion();
	const Tag = motion[as];
	return (
		<Tag
			className={className}
			initial={reduce ? { opacity: 0 } : { opacity: 0, y }}
			whileInView={{ opacity: 1, y: 0 }}
			viewport={{ once: true, margin: '0px 0px -12% 0px' }}
			transition={{ duration: reduce ? dur.fast : dur.slow, ease, delay: reduce ? 0 : delay }}
		>
			{children}
		</Tag>
	);
}

/** Large editorial section heading with its small mono label. */
export function SectionHead({ label, title, lede, align = 'left' }: { label: string; title: ReactNode; lede?: ReactNode; align?: 'left' | 'center' }) {
	return (
		<header className={`h-section-head ${align === 'center' ? 'is-center' : ''}`}>
			<Reveal>
				<p className="h-label">{label}</p>
			</Reveal>
			<Reveal delay={0.06}>
				<h2 className="h-title">{title}</h2>
			</Reveal>
			{lede && (
				<Reveal delay={0.12}>
					<p className="h-lede">{lede}</p>
				</Reveal>
			)}
		</header>
	);
}

export function Mark({ size = 28 }: { size?: number }) {
	return <img className="h-mark" src={`${import.meta.env.BASE_URL}yuna-mark-128.png`} width={size} height={size} alt="" draggable={false} />;
}

export function Kbd({ children, wide = false, lit = false }: { children: ReactNode; wide?: boolean; lit?: boolean }) {
	return <kbd className={`h-kbd ${wide ? 'is-wide' : ''} ${lit ? 'is-lit' : ''}`}>{children}</kbd>;
}

export function Shortcut({ accelerator }: { accelerator: string }) {
	const parts = (accelerator || 'Control+Space').replace('Control', 'Ctrl').split('+');
	return (
		<span className="h-shortcut" aria-label={parts.join(' plus ')}>
			{parts.map((part, i) => (
				<span key={part} className="h-shortcut-part">
					{i > 0 && <span className="h-plus" aria-hidden="true">+</span>}
					<Kbd wide={part === 'Space'}>{part}</Kbd>
				</span>
			))}
		</span>
	);
}

/** Every capability and demo says plainly what it is: available, needs Gemini, experimental, preview or live. */
export type Availability = 'available' | 'gemini' | 'experimental' | 'not-yet' | 'preview' | 'live' | 'example';
const TAG_TEXT: Record<Availability, string> = {
	available: 'Available',
	gemini: 'Needs Gemini',
	experimental: 'Experimental',
	'not-yet': 'Not yet',
	preview: 'Preview · illustrative',
	live: 'Live',
	example: 'Example',
};
export function Tag({ kind, children }: { kind: Availability; children?: ReactNode }) {
	return (
		<span className={`h-tag is-${kind}`}>
			{kind === 'live' && <span className="h-tag-dot" aria-hidden="true" />}
			{children ?? TAG_TEXT[kind]}
		</span>
	);
}

export function StatusDot({ phase }: { phase: Phase }) {
	return <span className={`h-status-dot is-${phase}`} aria-hidden="true" />;
}

export function scrollToId(id: string) {
	const target = document.getElementById(id);
	if (!target) return;
	const reduce = document.documentElement.dataset.motion === 'reduced' || (document.documentElement.dataset.motion !== 'full' && matchMedia('(prefers-reduced-motion: reduce)').matches);
	target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
}
