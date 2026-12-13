// Which files Yuna may touch, decided here in the shell whatever the agent asks. Windows itself, installed programs,
// app data (browser profiles, Yuna's own keys), credential folders and drive/home roots are protected. Paths are
// normalised first, so `..` and forward slashes can't step around a rule. Pure, so it's tested without a disk.
import { win32 } from 'node:path';

export type PathEnv = {
	home: string;
	windir: string;
	programFiles: string[];
	programData: string;
	appData: string;
	localAppData: string;
	yunaData: string;
};

export function pathEnv(home: string, yunaData: string, env: NodeJS.ProcessEnv = process.env): PathEnv {
	return {
		home,
		windir: env.SystemRoot || env.windir || 'C:\\Windows',
		programFiles: [env.ProgramFiles, env['ProgramFiles(x86)'], env.ProgramW6432].filter((p): p is string => !!p),
		programData: env.ProgramData || 'C:\\ProgramData',
		appData: env.APPDATA || win32.join(home, 'AppData', 'Roaming'),
		localAppData: env.LOCALAPPDATA || win32.join(home, 'AppData', 'Local'),
		yunaData,
	};
}

const CREDENTIAL_FOLDERS = ['.ssh', '.aws', '.azure', '.gnupg', '.kube', '.docker', '.config\\gcloud'];
const DOCUMENT_EXTENSIONS = new Set(['txt', 'md', 'markdown', 'epub', 'pdf', 'docx', 'pptx', 'xlsx']);
export const MAX_DOCUMENT_BYTES = 10 * 1024 * 1024; // the agent's WebSocket takes 16 MB; base64 adds a third

function key(p: string): string {
	return win32.normalize(p).replace(/[\\]+$/, '').toLowerCase();
}

function inside(child: string, parent: string): boolean {
	const c = key(child);
	const p = key(parent);
	return c === p || c.startsWith(p + '\\');
}

/** Why `path` is off limits, or null when it's an ordinary user file. */
export function protectedReason(path: string, env: PathEnv): string | null {
	if (!/^[a-zA-Z]:[\\/]/.test(path)) return 'only full paths on a local drive are allowed';
	if (/^[a-zA-Z]:[\\/]*$/.test(path)) return 'a whole drive is protected';
	const normal = win32.normalize(path);
	if (key(normal) === key(env.home)) return 'your home folder itself is protected';
	if (/[<>"|?*]/.test(normal.slice(2)) || /(^|\\)(con|prn|aux|nul|com\d|lpt\d)(\.[^\\]*)?$/i.test(normal)) return 'that is a device name, not a file';
	const roots: [string, string][] = [
		[env.windir, 'Windows system files are protected'],
		...env.programFiles.map((p): [string, string] => [p, 'installed programs are protected']),
		[env.programData, 'shared program data is protected'],
		[env.yunaData, "Yuna's own keys and settings are protected"],
		[env.appData, 'app data is protected'],
		[env.localAppData, 'app data is protected'],
		...CREDENTIAL_FOLDERS.map((f): [string, string] => [win32.join(env.home, f), 'credential folders are protected']),
	];
	for (const [root, reason] of roots) if (inside(normal, root)) return reason;
	return null;
}

// Keys, password stores and settings secrets are never attached to a website, whoever asks.
const SECRET_EXTENSIONS = new Set(['pem', 'key', 'pfx', 'p12', 'ppk', 'kdbx', 'kdb', 'env', 'keystore', 'jks', 'ovpn', 'rdp']);
const SECRET_NAMES = /^(\.env(\..*)?|id_(rsa|dsa|ecdsa|ed25519)|\.npmrc|\.netrc|\.git-credentials|credentials(\.json)?|secrets?\.(json|ya?ml|txt))$/i;
export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024;

/** Null when `path` (of `size` bytes) may be attached to a website after the owner's yes, else what to tell them. */
export function checkUploadPath(path: string, size: number, env: PathEnv): string | null {
	const reason = protectedReason(path, env);
	if (reason) return `That file is protected: ${reason}.`;
	const name = win32.basename(win32.normalize(path));
	if (SECRET_NAMES.test(name) || SECRET_EXTENSIONS.has(win32.extname(name).slice(1).toLowerCase())) return 'That looks like a key or password file, so I never upload it.';
	if (size > MAX_UPLOAD_BYTES) return 'That file is too large to upload (over 200 MB).';
	return null;
}

/** Null when `path` (of `size` bytes) is a document Yuna may read aloud, else what to tell the user. */
export function checkDocumentPath(path: string, size: number, env: PathEnv): string | null {
	const reason = protectedReason(path, env);
	if (reason) return `That file is protected: ${reason}.`;
	const ext = win32.extname(path).slice(1).toLowerCase();
	if (!DOCUMENT_EXTENSIONS.has(ext)) return "I can't read that kind of file aloud. I read PDF, Word, PowerPoint, Excel, EPUB, text and Markdown.";
	if (size > MAX_DOCUMENT_BYTES) return 'That file is too large to read (over 10 MB).';
	return null;
}
