// Settings building blocks. Every control is a real input; disabled controls always say why.
import { motion } from 'motion/react';
import type { ReactNode } from 'react';
import { spring } from '../ui';

export function Group({ title, children, note }: { title?: string; children: ReactNode; note?: ReactNode }) {
	return (
		<div className="s-group">
			{title && <h3 className="s-group-title">{title}</h3>}
			<div className="s-group-body">{children}</div>
			{note && <p className="s-group-note">{note}</p>}
		</div>
	);
}

export function Row({ id, label, hint, children, status, disabledReason }: { id: string; label: ReactNode; hint?: ReactNode; children?: ReactNode; status?: ReactNode; disabledReason?: string }) {
	return (
		<div className={`s-row ${disabledReason ? 'is-disabled' : ''}`} id={`set-${id}`}>
			<div className="s-row-text">
				<div className="s-row-label">
					{label}
					{status}
				</div>
				{hint && <div className="s-row-hint">{hint}</div>}
				{disabledReason && <div className="s-row-why">{disabledReason}</div>}
			</div>
			{children && <div className="s-row-control">{children}</div>}
		</div>
	);
}

export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (value: boolean) => void; label: string; disabled?: boolean }) {
	return (
		<button role="switch" aria-checked={checked} aria-label={label} className={`s-switch ${checked ? 'is-on' : ''}`} onClick={() => onChange(!checked)} disabled={disabled}>
			<motion.span layout transition={spring} className="s-switch-knob" />
		</button>
	);
}

export function Select<T extends string | number>({ value, onChange, options, label, disabled }: { value: T; onChange: (value: T) => void; options: Array<[T, string]>; label: string; disabled?: boolean }) {
	return (
		<select
			className="s-select"
			aria-label={label}
			value={String(value)}
			disabled={disabled}
			onChange={(e) => {
				const raw = e.target.value;
				const match = options.find(([v]) => String(v) === raw);
				if (match) onChange(match[0]);
			}}
		>
			{options.map(([v, text]) => (
				<option key={String(v)} value={String(v)}>
					{text}
				</option>
			))}
		</select>
	);
}

export function Segmented<T extends string>({ value, onChange, options, label, id }: { value: T; onChange: (value: T) => void; options: Array<[T, string]>; label: string; id: string }) {
	return (
		<div className="h-segmented is-small" role="radiogroup" aria-label={label}>
			{options.map(([v, text]) => (
				<button key={v} role="radio" aria-checked={value === v} className={value === v ? 'is-active' : ''} onClick={() => onChange(v)}>
					{value === v && <motion.span layoutId={`seg-${id}`} className="h-segmented-pill" transition={spring} />}
					<span>{text}</span>
				</button>
			))}
		</div>
	);
}

export function Slider({ label, min, max, step, value, onChange, format }: { label: string; min: number; max: number; step: number; value: number; onChange: (v: number) => void; format: (v: number) => string }) {
	const fraction = (value - min) / (max - min);
	return (
		<span className="s-slider">
			<span className="s-slider-track">
				<span className="s-slider-fill" style={{ transform: `scaleX(${fraction})` }} />
			</span>
			<input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label={label} aria-valuetext={format(value)} />
			<span className="s-slider-value">{format(value)}</span>
		</span>
	);
}

export function Pill({ tone = 'neutral', children }: { tone?: 'ok' | 'warn' | 'off' | 'neutral'; children: ReactNode }) {
	return <span className={`s-pill is-${tone}`}>{children}</span>;
}

/** Two-step confirmation for destructive actions: no modal, no accidental clicks. */
export function Confirm({ label, confirmLabel, onConfirm, armed, setArmed, disabled }: { label: string; confirmLabel: string; onConfirm: () => void; armed: boolean; setArmed: (v: boolean) => void; disabled?: boolean }) {
	return armed ? (
		<span className="s-confirm" role="group" aria-label={confirmLabel}>
			<button
				className="h-btn is-small is-danger"
				autoFocus
				onClick={() => {
					onConfirm();
					setArmed(false);
				}}
			>
				{confirmLabel}
			</button>
			<button className="h-btn is-small is-ghost" onClick={() => setArmed(false)}>
				Cancel
			</button>
		</span>
	) : (
		<button className="h-btn is-small is-ghost" onClick={() => setArmed(true)} disabled={disabled}>
			{label}
		</button>
	);
}
