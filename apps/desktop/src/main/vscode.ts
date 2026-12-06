// Is VS Code installed, and is the Claude Code extension in it? Read from folder names only; nothing is run.
import { win32 } from 'node:path';

const CLAUDE = /^anthropic\.claude-code-(\d+(?:\.\d+)*)(?:-[\w-]+)?$/;

/** The newest Claude Code extension version among VS Code's extension folder names, or null. */
export function claudeExtensionVersion(folders: string[]): string | null {
	const versions = folders.map((name) => CLAUDE.exec(name)?.[1]).filter((v): v is string => !!v);
	if (!versions.length) return null;
	const parts = (v: string) => v.split('.').map(Number);
	versions.sort((a, b) => {
		const [x, y] = [parts(a), parts(b)];
		for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (y[i] ?? 0) - (x[i] ?? 0);
		return 0;
	});
	return versions[0];
}

export function vscodeCandidates(env: Record<string, string | undefined>): string[] {
	return [env.LOCALAPPDATA && win32.join(env.LOCALAPPDATA, 'Programs', 'Microsoft VS Code', 'Code.exe'), env.ProgramFiles && win32.join(env.ProgramFiles, 'Microsoft VS Code', 'Code.exe'), env['ProgramFiles(x86)'] && win32.join(env['ProgramFiles(x86)'], 'Microsoft VS Code', 'Code.exe')].filter(
		(p): p is string => !!p,
	);
}
