import assert from 'node:assert/strict';
import { test } from 'node:test';
import { claudeExtensionVersion, vscodeCandidates } from './vscode.ts';

test('the newest installed Claude Code extension is found by folder name', () => {
	const folders = ['ms-python.python-2026.1.0', 'anthropic.claude-code-2.1.336-win32-x64', 'anthropic.claude-code-2.1.337-win32-x64', 'saoudrizwan.claude-dev-4.1.28'];
	assert.equal(claudeExtensionVersion(folders), '2.1.337');
	assert.equal(claudeExtensionVersion(['anthropic.claude-code-2.10.0', 'anthropic.claude-code-2.9.9']), '2.10.0');
});

test('look-alike extensions do not count', () => {
	assert.equal(claudeExtensionVersion(['saoudrizwan.claude-dev-4.1.28', 'someone.anthropic.claude-code-1.0.0', 'anthropic.claude-codex-1.0.0']), null);
	assert.equal(claudeExtensionVersion([]), null);
});

test('VS Code is looked for where its installers put it', () => {
	const paths = vscodeCandidates({ LOCALAPPDATA: 'C:\\L', ProgramFiles: 'C:\\P' });
	assert.ok(paths.includes('C:\\L\\Programs\\Microsoft VS Code\\Code.exe'));
	assert.ok(paths.includes('C:\\P\\Microsoft VS Code\\Code.exe'));
});
