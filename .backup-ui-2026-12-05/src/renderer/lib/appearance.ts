import type { Settings } from '../../shared/contracts';

// Theme, motion, contrast and text size are explicit user settings ('system' follows Windows). Never inferred.
export function applyAppearance(settings: Pick<Settings, 'theme' | 'reducedMotion' | 'highContrast' | 'textScale'>): void {
	const root = document.documentElement;
	if (settings.theme === 'system') root.removeAttribute('data-theme');
	else root.dataset.theme = settings.theme;
	if (settings.reducedMotion === 'system') root.removeAttribute('data-motion');
	else root.dataset.motion = settings.reducedMotion === 'on' ? 'reduced' : 'full';
	if (settings.highContrast) root.dataset.contrast = 'high';
	else root.removeAttribute('data-contrast');
	root.style.setProperty('--text-scale', String(Math.min(1.6, Math.max(0.85, settings.textScale || 1))));
}
