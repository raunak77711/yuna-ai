import assert from 'node:assert/strict';
import { test } from 'node:test';
import { AgentConnection } from './agent.ts';

test('stop drops the socket at once instead of waiting for a close handshake (quitting took ~27 s)', () => {
	const connection = new AgentConnection('token');
	const calls: string[] = [];
	(connection as unknown as { socket: unknown }).socket = { close: () => calls.push('close'), terminate: () => calls.push('terminate') };
	connection.stop();
	assert.ok(calls.includes('terminate'));
});
