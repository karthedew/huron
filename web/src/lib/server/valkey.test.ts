// @vitest-environment node
import { EventEmitter } from 'node:events';
import { afterEach, expect, it, vi } from 'vitest';
import { SessionConnection, SessionUnavailable } from './valkey';

const connect = vi.hoisted(() => vi.fn());
const tls = vi.hoisted(() => vi.fn());
vi.mock('node:net', () => ({ connect, isIP: () => 0 }));
vi.mock('node:tls', () => ({ connect: tls }));

class Socket extends EventEmitter {
	readonly write = vi.fn();
	readonly destroy = vi.fn();
	readonly setNoDelay = vi.fn();
	readonly unref = vi.fn();
	data(value: string) {
		this.emit('data', Buffer.from(value));
	}
}

function setup(url = 'redis://server:6380') {
	const socket = new Socket();
	connect.mockReturnValue(socket);
	tls.mockReturnValue(socket);
	const client = new SessionConnection({
		provider: 'valkey',
		key: Buffer.alloc(32),
		url: new URL(url),
		timeoutMs: 1000
	});
	return { socket, client };
}
afterEach(() => {
	vi.useRealTimers();
	vi.clearAllMocks();
});

it('authenticates once over TLS and decodes split and pipelined replies in order', async () => {
	const { socket, client } = setup('rediss://svc:pa%24s@server:6380');
	const pending = Promise.all([
		client.command('GET', 'a'),
		client.command('GET', 'b'),
		client.command('ZCOUNT', 'x', '0', '+inf')
	]);
	expect(tls).toHaveBeenCalledExactlyOnceWith({ host: 'server', port: 6380, servername: 'server' });
	expect(socket.write).toHaveBeenCalledExactlyOnceWith(
		'*3\r\n$4\r\nAUTH\r\n$3\r\nsvc\r\n$4\r\npa$s\r\n'
	);
	socket.data('+O');
	socket.data('K\r\n');
	await vi.waitFor(() => expect(socket.write).toHaveBeenCalledTimes(4));
	socket.data('$6\r\nsol');
	socket.data('ar!\r\n$-1\r\n:7\r\n');
	await expect(pending).resolves.toEqual(['solar!', null, 7]);
	client.close();
});
it.each(['-ERR private\r\n', '$2097152\r\n', '$2\r\nxx!!', '*4\r\n', 'x'.repeat(65)])(
	'drops the entire pipeline on a bad reply %s',
	async (value) => {
		const { socket, client } = setup();
		const replies = Promise.allSettled([client.command('GET', 'a'), client.command('GET', 'b')]);
		socket.data(value);
		for (const result of await replies)
			expect(result).toEqual({ status: 'rejected', reason: new SessionUnavailable() });
		expect(socket.destroy).toHaveBeenCalledOnce();
	}
);
it('expires slow operations, reconnects only on a fresh request and ignores late frames', async () => {
	vi.useFakeTimers();
	const { socket, client } = setup();
	const reply = client.command('EVAL', 'a');
	vi.advanceTimersByTime(1000);
	await expect(reply).rejects.toThrow(SessionUnavailable);
	expect(socket.write).toHaveBeenCalledOnce();
	const fresh = new Socket();
	connect.mockReturnValue(fresh);
	const recovered = client.command('GET', 'x');
	socket.data(':99\r\n');
	fresh.data('$-1\r\n');
	expect(await recovered).toBeNull();
	client.close();
});
it('refuses commands when authentication fails', async () => {
	const { socket, client } = setup('redis://:private@host');
	const reply = client.command('GET', 'secret');
	socket.data('-NOAUTH\r\n');
	await expect(reply).rejects.toThrow(SessionUnavailable);
	expect(socket.write).toHaveBeenCalledOnce();
});
it('drops a connection to a demoted primary and resolves the endpoint again', async () => {
	const { socket, client } = setup();
	const pending = client.command('EVAL', 'probe', '1', 'key');
	socket.data('-READONLY You cannot write against a read only replica.\r\n');
	await expect(pending).rejects.toThrow(SessionUnavailable);
	expect(socket.destroy).toHaveBeenCalledOnce();
	const fresh = new Socket();
	connect.mockReturnValue(fresh);
	const recovered = client.command('EVAL', 'probe', '1', 'key');
	fresh.data('$1\r\n1\r\n');
	await expect(recovered).resolves.toBe('1');
	client.close();
});
it('does not retry a write after a socket error', async () => {
	const { socket, client } = setup();
	const reply = client.command('EVAL', 'x');
	socket.emit('error', new Error('sensitive'));
	await expect(reply).rejects.toThrow(SessionUnavailable);
	expect(socket.write).toHaveBeenCalledOnce();
});
it('sanitizes synchronous connection and write errors and drops affected commands', async () => {
	const { socket, client } = setup();
	connect.mockImplementationOnce(() => {
		throw new Error('sensitive');
	});
	await expect(client.command('GET', 'a')).rejects.toThrow(SessionUnavailable);
	const earlier = client.command('GET', 'a');
	socket.write.mockImplementationOnce(() => {
		throw new Error('sensitive');
	});
	await expect(client.command('GET', 'b')).rejects.toThrow(SessionUnavailable);
	await expect(earlier).rejects.toThrow(SessionUnavailable);
	expect(socket.destroy).toHaveBeenCalledOnce();
});
it('bounds commands while waiting for the authentication response', async () => {
	vi.useFakeTimers();
	const { client, socket } = setup('redis://:private@server');
	const waiting = Promise.allSettled(
		Array.from({ length: 1024 }, () => client.command('GET', 'a'))
	);
	await expect(client.command('GET', 'overflow')).rejects.toThrow(SessionUnavailable);
	expect(socket.write).toHaveBeenCalledOnce();
	client.close();
	expect((await waiting).every((outcome) => outcome.status === 'rejected')).toBe(true);
});
