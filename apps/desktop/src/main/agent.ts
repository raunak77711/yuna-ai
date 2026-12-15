// The trusted connection to the agent service. Only the main process holds the local token; renderers never do.
// Reconnects with backoff and resumes from the last event sequence, which replays observations only.
import { EventEmitter } from 'node:events';
import WebSocket from 'ws';
import { AgentEvent } from '../shared/contracts.ts';

export const AGENT_HTTP = 'http://127.0.0.1:8765';
const AGENT_WS = 'ws://127.0.0.1:8765/ws';

export class AgentConnection extends EventEmitter {
	private socket: WebSocket | null = null;
	private lastSequence: number | null = null;
	private retry = 0;
	private closed = false;
	private timer: NodeJS.Timeout | null = null;
	state: 'connecting' | 'connected' | 'offline' | 'unauthorized' = 'connecting';

	private readonly token: string;

	constructor(token: string) {
		super();
		this.token = token;
	}

	start(): void {
		this.closed = false;
		this.connect();
	}

	private setState(state: AgentConnection['state'], detail = ''): void {
		this.state = state;
		this.emit('state', state, detail);
	}

	private connect(): void {
		if (this.closed) return;
		this.setState('connecting');
		const socket = new WebSocket(AGENT_WS, { handshakeTimeout: 3000, perMessageDeflate: false });
		this.socket = socket;
		socket.on('open', () => {
			socket.send(JSON.stringify({ type: 'auth', token: this.token, last_sequence: this.lastSequence }));
			this.retry = 0;
			this.setState('connected');
		});
		socket.on('message', (data) => {
			let parsed: unknown;
			try {
				parsed = JSON.parse(data.toString());
			} catch {
				return;
			}
			const result = AgentEvent.safeParse(parsed);
			if (!result.success) {
				// Never forward something that doesn't match the contract. Report where it failed (schema paths only).
				const kind = (parsed as { event_type?: unknown })?.event_type;
				this.emit('rejected', String(kind), result.error.issues.slice(0, 3).map((i) => `${i.path.join('.')}: ${i.message}`).join('; '));
				return;
			}
			this.lastSequence = result.data.sequence;
			this.emit('event', result.data);
		});
		socket.on('close', (code) => {
			this.socket = null;
			if (code === 4401) {
				this.setState('unauthorized', 'The local token was rejected: Yuna and her service use different settings files. See Troubleshooting (docs/troubleshooting.md), then restart.');
				return;
			}
			this.setState('offline', 'Yuna’s service isn’t reachable yet. See the startup steps on the home page.');
			this.scheduleReconnect();
		});
		socket.on('error', () => {
			/* close follows */
		});
	}

	private scheduleReconnect(): void {
		if (this.closed) return;
		const delay = Math.min(5000, 250 * 2 ** this.retry++);
		this.timer = setTimeout(() => this.connect(), delay);
	}

	send(command: Record<string, unknown>): boolean {
		if (!this.socket || this.socket.readyState !== WebSocket.OPEN) return false;
		// command_id lets the agent de-duplicate a command re-sent after a reconnect.
		this.socket.send(JSON.stringify({ command_id: `cmd_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`, ...command }));
		return true;
	}

	async post(path: string, body: ArrayBuffer | Buffer, contentType: string, query = ''): Promise<unknown> {
		const response = await fetch(`${AGENT_HTTP}${path}${query}`, {
			method: 'POST',
			headers: { authorization: `Bearer ${this.token}`, 'content-type': contentType },
			body: body as BodyInit,
		});
		if (!response.ok) throw new Error(`agent ${response.status}`);
		return response.json();
	}

	/** POST JSON, read the answer as bytes (one spoken sentence as a WAV). */
	async bytes(path: string, body: unknown): Promise<Uint8Array> {
		const response = await fetch(`${AGENT_HTTP}${path}`, {
			method: 'POST',
			headers: { authorization: `Bearer ${this.token}`, 'content-type': 'application/json' },
			body: JSON.stringify(body),
		});
		if (!response.ok) throw new Error(`agent ${response.status}`);
		return new Uint8Array(await response.arrayBuffer());
	}

	async request(path: string, method = 'GET', body?: unknown): Promise<unknown> {
		const response = await fetch(`${AGENT_HTTP}${path}`, {
			method,
			headers: { authorization: `Bearer ${this.token}`, 'content-type': 'application/json' },
			body: body === undefined ? undefined : JSON.stringify(body),
		});
		if (!response.ok) throw new Error(`agent ${response.status}`);
		return response.json();
	}

	/** POST and read a newline-delimited JSON stream (model download progress). */
	async stream(path: string, body: unknown, onLine: (line: Record<string, unknown>) => void): Promise<void> {
		const response = await fetch(`${AGENT_HTTP}${path}`, {
			method: 'POST',
			headers: { authorization: `Bearer ${this.token}`, 'content-type': 'application/json' },
			body: JSON.stringify(body),
		});
		if (!response.ok || !response.body) throw new Error(`agent ${response.status}`);
		const decoder = new TextDecoder();
		let buffer = '';
		for await (const chunk of response.body as unknown as AsyncIterable<Uint8Array>) {
			buffer += decoder.decode(chunk, { stream: true });
			let newline: number;
			while ((newline = buffer.indexOf('\n')) >= 0) {
				const line = buffer.slice(0, newline).trim();
				buffer = buffer.slice(newline + 1);
				if (line) onLine(JSON.parse(line));
			}
		}
	}

	stop(): void {
		this.closed = true;
		if (this.timer) clearTimeout(this.timer);
		// Terminate, don't close: a close handshake can wait up to 30 s for the server, which held up quitting Yuna.
		this.socket?.terminate();
	}
}
