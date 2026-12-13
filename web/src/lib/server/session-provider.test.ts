// @vitest-environment node
import { randomBytes } from 'node:crypto';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SessionError, type NewSession } from './sessions';
import { ValkeySessions, sessionKey } from './session-provider';
import { SessionConnection, SessionUnavailable, type Reply, type SessionCommands } from './valkey';

const key = randomBytes(32);
const user = (): NewSession => ({
	huronToken: 'server-side-token',
	tokenExpiresAt: new Date(Date.now() + 90000).toISOString(),
	subject: 'sub-erin',
	name: 'Erin Example',
	groups: ['solar-readers']
});

/** A stand-in for the primary. The live test below covers the actual atomic script. */
class Records implements SessionCommands {
	items = new Map<string, string>();
	writes: string[][] = [];
	status = 1;
	readOnly = false;
	async command(op: string, ...args: string[]): Promise<Reply> {
		if (op === 'GET') return this.items.get(args[0]) ?? null;
		if (op === 'ZCOUNT') return this.items.size;
		if (op !== 'EVAL') throw new Error('unexpected command');
		if (this.readOnly && args[0].includes("'SET'")) throw new SessionUnavailable();
		if (args[1] === '2') return args[2] === args[3] ? '1' : (this.items.get(args[2]) ?? null);
		this.writes.push(args);
		if (this.status !== 1) return this.status;
		const record = args[2];
		const [operation, , payload] = args.slice(2 + Number(args[1]));
		if (operation === 'create') {
			this.items.set(record, payload);
			if (args[1] === '7') this.items.delete(args[7]);
		} else if (operation === 'delete') this.items.delete(record);
		else throw new Error('unexpected operation');
		return 1;
	}
}
afterEach(() => {
	vi.useRealTimers();
});

describe('shared sessions', () => {
	it('keeps credentials and user attributes out of keys and stored values across restarts', async () => {
		const primary = new Records();
		const original = new ValkeySessions(primary, key);
		const replica = new ValkeySessions(primary, Buffer.from(key));
		const data = user();
		const { id, maxAgeSeconds } = await original.create(data);
		expect(id).toMatch(/^[a-zA-Z0-9_-]{43}$/);
		expect(maxAgeSeconds).toBeLessThanOrEqual(60);
		expect(maxAgeSeconds).toBeGreaterThanOrEqual(59);
		const saved = JSON.stringify(primary.writes);
		for (const value of [data.huronToken, id, data.subject, data.name, ...data.groups])
			expect(saved).not.toContain(value);
		const found = await replica.load(id);
		expect(found).toMatchObject({
			token: data.huronToken,
			user: { name: data.name, subject: data.subject, groups: data.groups }
		});
		expect(JSON.stringify(found?.user)).not.toContain(data.huronToken);
		expect(await replica.counts()).toEqual({ users: 1, sessions: 1 });
		expect(await new ValkeySessions(primary, randomBytes(32)).load(id)).toBeUndefined();
		expect(sessionKey(key, 'oidc')).not.toEqual(sessionKey(key, 'data'));
		await replica.delete(id);
		expect(await original.load(id)).toBeUndefined();
		await original.delete(id);
		expect(await replica.counts()).toEqual({ users: 0, sessions: 0 });
	});
	it('rejects substitution, corruption, invalid cookies and storage errors', async () => {
		const primary = new Records();
		const store = new ValkeySessions(primary, key);
		const { id } = await store.create(user());
		await store.create({ ...user(), name: 'A different user' });
		const [first, second] = [...primary.items.keys()];
		primary.items.set(first, primary.items.get(second)!);
		await expect(store.load(id)).rejects.toThrow(SessionUnavailable);
		primary.items.set(first, 'broken');
		await expect(store.load(id)).rejects.toThrow(SessionUnavailable);
		expect(await store.load('invalid')).toBeUndefined();
		primary.status = 0;
		await expect(store.create(user())).rejects.toThrow(new SessionError('capacity'));
		primary.status = -1;
		await expect(store.create(user())).rejects.toThrow(new SessionError('expired'));
		primary.status = -2;
		await expect(store.create(user())).rejects.toThrow(SessionUnavailable);
	});
	it('stops serving valid records from a read-only primary and recovers after promotion', async () => {
		const primary = new Records();
		const store = new ValkeySessions(primary, key);
		const { id } = await store.create(user());
		primary.readOnly = true;
		await expect(store.load(id)).rejects.toThrow(SessionUnavailable);
		await expect(store.counts()).rejects.toThrow(SessionUnavailable);
		await expect(store.delete(id)).rejects.toThrow(SessionUnavailable);
		primary.readOnly = false;
		expect((await store.load(id))?.token).toBe(user().huronToken);
	});
	it('preserves the prior signed-in user on failed replacement and revokes it on success', async () => {
		const primary = new Records();
		const store = new ValkeySessions(primary, key);
		const { id } = await store.create(user());
		const next = { ...user(), subject: 'different' };
		for (const result of [0, -1, -2]) {
			primary.status = result;
			await expect(store.create(next, id)).rejects.toThrow();
			expect((await store.load(id))?.user.subject).toBe(user().subject);
		}
		primary.status = 1;
		const rotated = await store.create(next, id);
		expect(await store.load(id)).toBeUndefined();
		expect((await store.load(rotated.id))?.user.subject).toBe(next.subject);
		expect(primary.items.size).toBe(1);
	});
	it('enforces the 30 second margin even if a record outlives its TTL', async () => {
		vi.useFakeTimers();
		const primary = new Records();
		const store = new ValkeySessions(primary, key);
		const data = user();
		const { id } = await store.create(data);
		vi.advanceTimersByTime(60000);
		expect(await store.load(id)).toBeUndefined();
		await expect(store.create(data)).rejects.toThrow(new SessionError('expired'));
	});
});

const url = process.env.HURON_TEST_WEB_VALKEY_URL;
it.skipIf(!url)('enforces the session cap atomically on a disposable Valkey primary', async () => {
	const connect = () =>
		new SessionConnection({ url: new URL(url!), key, provider: 'valkey', timeoutMs: 2000 });
	const a = connect(),
		b = connect();
	const first = new ValkeySessions(a, key),
		second = new ValkeySessions(b, key);
	try {
		const oldest = await first.create(user());
		const others = await Promise.all(
			Array.from({ length: 10 }, (_, i) => (i % 2 ? first : second).create(user()))
		);
		const unrelated = await second.create({ ...user(), subject: 'other' });
		expect(await second.load(oldest.id)).toBeUndefined();
		expect(await first.counts()).toEqual({ sessions: 11, users: 2 });
		const previous = others[4];
		others[4] = await second.create(user(), previous.id);
		expect(await first.load(previous.id)).toBeUndefined();
		expect(await first.counts()).toEqual({ sessions: 11, users: 2 });
		const switched = await first.create({ ...user(), subject: 'switched' }, unrelated.id);
		expect(await second.load(unrelated.id)).toBeUndefined();
		expect(await first.counts()).toEqual({ sessions: 11, users: 2 });
		// Switching back to a full account retires both the other account and our oldest login.
		const back = await second.create(user(), switched.id);
		expect(await first.load(switched.id)).toBeUndefined();
		expect(await first.counts()).toEqual({ sessions: 10, users: 1 });
		a.close();
		const live = await Promise.all(others.map(({ id }) => second.load(id)));
		expect(live.filter(Boolean)).toHaveLength(9);
		expect((await second.load(back.id))?.token).toBe(user().huronToken);
		for (const session of [...others, back]) {
			await second.delete(session.id);
		}
		expect(await first.counts()).toEqual({ sessions: 0, users: 0 });
	} finally {
		a.close();
		b.close();
	}
});
