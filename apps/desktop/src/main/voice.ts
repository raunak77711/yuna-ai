// Small, pure rules for what the capsule may tell main about an utterance. The renderer is untrusted: everything is
// re-checked here before it reaches the agent.

/** The share of an utterance recorded while Yuna's own voice played (0..1). Anything else, from any renderer, is 0. */
export function echoOverlap(meta: unknown): number {
	const value = meta && typeof meta === 'object' ? (meta as { overlap?: unknown }).overlap : undefined;
	return typeof value === 'number' && Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0;
}
