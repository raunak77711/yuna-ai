// Pictures Yuna saves or looks at: the pure rules, kept apart from the windows so they're tested without Electron.
const PNG = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

/** The bytes of a base64 PNG, or null when it isn't one. Nothing else is ever written under a .png name. */
export function decodePng(base64: string): Buffer | null {
	const bytes = Buffer.from(base64, 'base64');
	return bytes.length > PNG.length && PNG.every((value, index) => bytes[index] === value) ? bytes : null;
}

/** "Yuna page 2026-12-12-10-04-05.png", in local time so the name matches the owner's clock. */
export function pictureName(kind: string, now: Date, extension = 'png'): string {
	const two = (value: number) => String(value).padStart(2, '0');
	const stamp = `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}-${two(now.getHours())}-${two(now.getMinutes())}-${two(now.getSeconds())}`;
	return `Yuna ${kind.replace(/[^\w -]/g, '').trim() || 'picture'} ${stamp}.${extension}`;
}

/** The size to ask for when a picture is only going to a vision model: never larger than `max` on its long side. */
export function fitWithin(width: number, height: number, max = 1600): { width: number; height: number } {
	const scale = Math.min(1, max / Math.max(width, height, 1));
	return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/** desktopCapturer names a window source "window:<hwnd>:0". */
export function sourceForWindow<T extends { id: string }>(sources: T[], hwnd: number): T | undefined {
	return hwnd ? sources.find((source) => source.id.startsWith(`window:${hwnd}:`)) : undefined;
}

/** What each renderer may use from getUserMedia: the microphone for Yuna's own pages, video only in the camera window. */
export function mediaAllowed(url: string, wantsVideo: boolean, isCameraWindow: boolean): boolean {
	return url.startsWith('file://') && (!wantsVideo || isCameraWindow);
}
