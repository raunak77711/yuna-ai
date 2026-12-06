// First run without scripts: the installed app keeps its settings file in %APPDATA%\Yuna\.env and fills in the two local
// secrets the first time it starts (the shared token between this app and the agent, and the key that encrypts saved
// profile values). An existing value is never replaced: a new data key would make everything saved so far unreadable.
// The file is written once, readable only through the owner's own profile folder; its values are never logged.

export interface EnvFs {
	exists(path: string): boolean;
	read(path: string): string;
	write(path: string, text: string): void;
	random(bytes: number): Uint8Array;
}

export const SECRET_KEYS = ['YUNA_LOCAL_TOKEN', 'YUNA_DATA_KEY'] as const;

const hex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
// The agent reads YUNA_DATA_KEY as a Fernet key: 32 bytes, URL-safe base64 (44 characters with padding).
const urlsafeBase64 = (bytes: Uint8Array) => Buffer.from(bytes).toString('base64').replace(/\+/g, '-').replace(/\//g, '_');

function fresh(key: (typeof SECRET_KEYS)[number], fs: EnvFs): string {
	return key === 'YUNA_LOCAL_TOKEN' ? hex(fs.random(32)) : urlsafeBase64(fs.random(32));
}

/**
 * Makes sure `file` exists (from `template` when it doesn't) and has both local secrets. Returns which secrets were
 * generated now; an empty list means the file already had them.
 */
export function ensureLocalEnv(file: string, template: string | null, fs: EnvFs): { created: boolean; generated: string[] } {
	const created = !fs.exists(file);
	const text = created ? (template ?? '') : fs.read(file);
	const eol = text.includes('\r\n') ? '\r\n' : '\n';
	const lines = text.split(/\r?\n/);
	const generated: string[] = [];
	for (const key of SECRET_KEYS) {
		const index = lines.findIndex((line) => new RegExp(`^\\s*${key}\\s*=`).test(line));
		if (index < 0) {
			if (lines.length && lines.at(-1) === '') lines.splice(lines.length - 1, 0, `${key}=${fresh(key, fs)}`);
			else lines.push(`${key}=${fresh(key, fs)}`);
			generated.push(key);
		} else if (new RegExp(`^\\s*${key}\\s*=\\s*$`).test(lines[index])) {
			lines[index] = `${key}=${fresh(key, fs)}`;
			generated.push(key);
		}
	}
	if (created || generated.length) fs.write(file, lines.join(eol));
	return { created, generated };
}
