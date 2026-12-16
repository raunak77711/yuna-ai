// Which requests a window may make of the Yuna service, and who may make them. Everything else is refused in the main
// process before it is sent: a page that went wrong inside a window can only do what this list says.

export type RouteOrigin = 'home' | 'window' | 'widget' | 'other';

// A model name has slashes and dots ("library/llama3.2:3b") but never a ".." step: URLs resolve those before they are sent,
// which would turn a model delete into a request for some other route.
const MODEL = String.raw`(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._:\/-]{0,120}`;

export const AGENT_ROUTES: Array<[string, RegExp]> = [
	['GET', /^\/v1\/(profile|workflows|activity|diagnostics|export|preferences|nexus|reminders)$/],
	['GET', /^\/v1\/audit(\?limit=\d{1,4})?$/],
	['POST', /^\/v1\/reminders$/],
	['PUT', /^\/v1\/reminders\/rem_[a-f0-9]{12}$/],
	['DELETE', /^\/v1\/reminders\/rem_[a-f0-9]{12}$/],
	['PUT', /^\/v1\/(profile|preferences)\/[a-z_]{1,40}$/],
	['DELETE', /^\/v1\/(profile\/[a-z_]{1,40}|preferences\/[a-z_]{1,40}|workflows\/wf_[a-f0-9]{12}|activity)$/],
	['PUT', /^\/v1\/workflows\/wf_[a-f0-9]{12}$/],
	['POST', /^\/v1\/diagnostics\/gemini$/],
	['GET', /^\/v1\/ai\/(status|models)$/],
	['PUT', /^\/v1\/ai\/config$/],
	['PUT', /^\/v1\/ai\/key$/],
	['DELETE', /^\/v1\/ai\/key$/],
	['POST', /^\/v1\/ai\/models\/unload$/],
	['DELETE', new RegExp(`^/v1/ai/models/${MODEL}$`)],
	['GET', /^\/v1\/(options|today)$/],
	['PUT', /^\/v1\/options$/],
	['POST', /^\/v1\/organizer$/],
	['GET', /^\/v1\/accounts$/],
	['POST', /^\/v1\/accounts(\/forget)?$/],
	['GET', /^\/v1\/sites$/],
	['DELETE', /^\/v1\/sites\/[a-z0-9.-]{1,200}$/],
	['PUT', /^\/v1\/sites\/[a-z0-9.-]{1,200}\/block$/],
];

export function agentRouteAllowed(method: string, path: string, origin: RouteOrigin): boolean {
	if (origin === 'other') return false;
	// The widget can read nothing and change nothing but the day's list (ticking things off).
	if (origin === 'widget' && !(method === 'POST' && path === '/v1/organizer')) return false;
	// How much to ask, the Gemini key and the saved sign-ins belong to the home window only.
	if (((path === '/v1/options' && method === 'PUT') || path === '/v1/ai/key' || path.startsWith('/v1/accounts')) && origin !== 'home') return false;
	return AGENT_ROUTES.some(([m, pattern]) => m === method && pattern.test(path));
}
