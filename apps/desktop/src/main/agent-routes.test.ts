import assert from 'node:assert/strict';
import { test } from 'node:test';
import { AGENT_ROUTES, agentRouteAllowed } from './agent-routes.ts';

const home = (method: string, path: string) => agentRouteAllowed(method, path, 'home');

test('the routes the windows really use are allowed', () => {
	for (const [method, path] of [['GET', '/v1/profile'], ['GET', '/v1/audit?limit=50'], ['POST', '/v1/reminders'], ['PUT', '/v1/reminders/rem_0123456789ab'], ['DELETE', '/v1/workflows/wf_0123456789ab'], ['GET', '/v1/ai/models'], ['DELETE', '/v1/ai/models/library/llama3.2:3b'], ['DELETE', '/v1/sites/example.com'], ['POST', '/v1/organizer']]) {
		assert.equal(home(method, path), true, `${method} ${path}`);
	}
});

test('anything not on the list is refused, whatever the window', () => {
	for (const [method, path] of [['GET', '/v1/secrets'], ['POST', '/v1/voice/wake'], ['DELETE', '/v1/profile'], ['GET', '/v1/profile/name'], ['PATCH', '/v1/profile'], ['GET', '/health'], ['GET', 'v1/profile'], ['GET', '/v1/profile/'], ['GET', '/v1/profile?x=1'], ['GET', '//evil.example/v1/profile']]) {
		assert.equal(home(method, path), false, `${method} ${path}`);
		assert.equal(agentRouteAllowed(method, path, 'window'), false, `${method} ${path}`);
	}
});

test('a model name cannot walk out of its folder to another route', () => {
	for (const path of ['/v1/ai/models/a/../../workflows/wf_0123456789ab', '/v1/ai/models/..', '/v1/ai/models/x/..', '/v1/ai/models/a..b', '/v1/ai/models/%2e%2e/x', '/v1/ai/models/a?x=1', '/v1/ai/models/a#b', '/v1/ai/models/']) {
		assert.equal(home('DELETE', path), false, path);
	}
	assert.equal(home('DELETE', '/v1/ai/models/library/llama3.2:3b'), true);
	assert.equal(home('DELETE', '/v1/ai/models/qwen2.5-vl:7b'), true);
});

test('ids must be the shape the service makes', () => {
	assert.equal(home('DELETE', '/v1/reminders/rem_xyz'), false);
	assert.equal(home('DELETE', '/v1/reminders/rem_0123456789abc'), false);
	assert.equal(home('DELETE', '/v1/workflows/wf_../../activity'), false);
	assert.equal(home('PUT', '/v1/workflows/wf_0123456789ab'), true);
	assert.equal(home('PUT', '/v1/workflows/wf_0123456789ab/../x'), false);
	assert.equal(home('PUT', '/v1/profile/Name'), false);
	assert.equal(home('PUT', '/v1/profile/' + 'a'.repeat(41)), false);
	assert.equal(home('DELETE', '/v1/sites/' + 'a'.repeat(201)), false);
	assert.equal(home('GET', '/v1/audit?limit=12345'), false);
});

test('how much to ask and the saved sign-ins belong to the home window only', () => {
	for (const [method, path] of [['PUT', '/v1/options'], ['PUT', '/v1/ai/key'], ['DELETE', '/v1/ai/key'], ['GET', '/v1/accounts'], ['POST', '/v1/accounts'], ['POST', '/v1/accounts/forget']]) {
		assert.equal(agentRouteAllowed(method, path, 'home'), true, `${method} ${path}`);
		assert.equal(agentRouteAllowed(method, path, 'window'), false, `${method} ${path}`);
		assert.equal(agentRouteAllowed(method, path, 'widget'), false, `${method} ${path}`);
	}
	assert.equal(home('GET', '/v1/ai/key'), false); // a saved key can be replaced or removed, never read
	assert.equal(agentRouteAllowed('GET', '/v1/options', 'window'), true); // reading how much she asks is for any of her windows
});

test('the widget can tick things off and do nothing else', () => {
	assert.equal(agentRouteAllowed('POST', '/v1/organizer', 'widget'), true);
	for (const [method, path] of [['GET', '/v1/today'], ['GET', '/v1/profile'], ['DELETE', '/v1/activity'], ['POST', '/v1/reminders'], ['GET', '/v1/organizer']]) {
		assert.equal(agentRouteAllowed(method, path, 'widget'), false, `${method} ${path}`);
	}
});

test('a page or window that is not one of ours gets nothing', () => {
	for (const [method, path] of AGENT_ROUTES.map(([m]) => [m, '/v1/profile'] as const)) assert.equal(agentRouteAllowed(method, path, 'other'), false);
	assert.equal(agentRouteAllowed('POST', '/v1/organizer', 'other'), false);
});
