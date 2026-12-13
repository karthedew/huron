import { connect, isIP, type Socket } from 'node:net';
import { connect as secureConnect } from 'node:tls';
import type { ValkeySettings } from './config';

export type Reply = string | number | null;

export interface SessionCommands {
	command(...args: string[]): Promise<Reply>;
}

/** Never include a socket address, credentials, a command or a server error in a failure. */
export class SessionUnavailable extends Error {
	constructor() {
		super('The session service is unavailable.');
		this.name = 'SessionUnavailable';
	}
}

const MAX_REPLY_BYTES = 1024 * 1024;
const MAX_PENDING = 1024;

interface Pending {
	resolve(reply: Reply): void;
	reject(error: Error): void;
	timer: ReturnType<typeof setTimeout>;
}

/**
 * A persistent, pipelined RESP2 connection for scalar replies only. Responses arrive in
 * command order. Losing a frame closes the entire connection. A write is never retried.
 */
export class SessionConnection implements SessionCommands {
	readonly #settings: ValkeySettings;
	readonly #pending: Pending[] = [];
	#commands = 0;
	#socket?: Socket;
	#authenticated?: Promise<void>;
	#input: Buffer = Buffer.alloc(0);

	constructor(settings: ValkeySettings) {
		this.#settings = settings;
	}

	async command(...args: string[]): Promise<Reply> {
		if (this.#commands >= MAX_PENDING) throw new SessionUnavailable();
		this.#commands++;
		try {
			const socket = this.#socket ?? this.#connect();
			if (this.#authenticated) await this.#authenticated;
			if (socket !== this.#socket) throw new SessionUnavailable();
			return await this.#send(socket, args);
		} catch {
			throw new SessionUnavailable();
		} finally {
			this.#commands--;
		}
	}

	close(): void {
		this.#socket?.destroy();
		this.#socket = undefined;
		this.#authenticated = undefined;
		this.#input = Buffer.alloc(0);
		for (const pending of this.#pending.splice(0)) {
			clearTimeout(pending.timer);
			pending.reject(new SessionUnavailable());
		}
	}

	#connect(): Socket {
		const { url } = this.#settings;
		const host = decodeURIComponent(url.hostname).replace(/^\[|\]$/g, '');
		const port = Number(url.port || 6379);
		const socket =
			url.protocol === 'rediss:'
				? secureConnect({ host, port, servername: isIP(host) ? undefined : host })
				: connect({ host, port });
		this.#socket = socket;
		socket.setNoDelay();
		socket.unref();
		const disconnect = () => {
			if (socket === this.#socket) this.close();
		};
		socket.on('error', disconnect).on('close', disconnect);
		socket.on('data', (chunk: Buffer) => {
			if (socket !== this.#socket) return;
			try {
				this.#receive(chunk);
			} catch {
				this.close();
			}
		});
		if (url.password) {
			const user = url.username ? [decodeURIComponent(url.username)] : [];
			this.#authenticated = this.#send(socket, [
				'AUTH',
				...user,
				decodeURIComponent(url.password)
			]).then((reply) => {
				if (reply !== 'OK') {
					disconnect();
					throw new SessionUnavailable();
				}
			});
		}
		return socket;
	}

	#send(socket: Socket, args: string[]): Promise<Reply> {
		const data = [
			'*' + args.length,
			...args.flatMap((arg) => ['$' + Buffer.byteLength(arg), arg]),
			''
		].join('\r\n');
		if (Buffer.byteLength(data) > MAX_REPLY_BYTES) return Promise.reject(new SessionUnavailable());
		return new Promise((resolve, reject) => {
			const timer = setTimeout(() => this.close(), this.#settings.timeoutMs);
			this.#pending.push({ resolve, reject, timer });
			try {
				socket.write(data);
			} catch {
				this.close();
			}
		});
	}

	#receive(chunk: Buffer): void {
		this.#input = Buffer.concat([this.#input, chunk]);
		while (this.#input.length) {
			const head = this.#pending[0];
			if (!head) throw new SessionUnavailable();
			const frame = parse(this.#input);
			if (!frame) return;
			this.#input = this.#input.subarray(frame.length);
			this.#pending.shift();
			clearTimeout(head.timer);
			head.resolve(frame.reply);
		}
	}
}

/** Parse exactly one complete frame. Wait for split headers and split bulk strings. */
function parse(data: Buffer): { reply: Reply; length: number } | undefined {
	const end = data.indexOf('\r\n');
	if (end > 64 || (end < 0 && data.length > 64)) throw new SessionUnavailable();
	if (end < 0) return;
	const header = data.toString('ascii', 0, end);
	const offset = end + 2;
	if (header === '$-1') return { reply: null, length: offset };
	if (header === '+OK') return { reply: 'OK', length: offset };
	if (!/^[:$]-?\d+$/.test(header)) throw new SessionUnavailable();
	const size = Number(header.slice(1));
	if (!Number.isSafeInteger(size)) throw new SessionUnavailable();
	if (header.startsWith(':')) return { reply: size, length: offset };
	if (size < 0 || size > MAX_REPLY_BYTES) throw new SessionUnavailable();
	const length = offset + size + 2;
	if (data.length < length) return;
	if (data[length - 2] !== 13 || data[length - 1] !== 10) throw new SessionUnavailable();
	return { reply: data.toString('utf8', offset, length - 2), length };
}
