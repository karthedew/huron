import { createCipheriv, createDecipheriv, createHmac, randomBytes } from 'node:crypto';
import type { Config } from './config';
import { JsonFields, parseJson } from './json';
import {
	EXPIRY_MARGIN_MS,
	SessionError,
	sessionStore,
	type ActiveSession,
	type NewSession,
	type CreatedSession,
	type SessionBackend,
	type SessionCounts
} from './sessions';
import { SessionConnection, SessionUnavailable, type SessionCommands } from './valkey';

const stores = new WeakMap<Config, SessionBackend>();

/** Resolve the configured session store. A shared-store failure never selects memory. */
export function sessionsFor(config: Config): SessionBackend {
	const settings = config.sessions;
	if (settings.provider === 'memory') return sessionStore();
	let store = stores.get(config);
	if (!store) {
		store = new ValkeySessions(new SessionConnection(settings), settings.key);
		stores.set(config, store);
	}
	return store;
}

/** Derive different keys for sign-in cookies, session records and key names. */
export function sessionKey(key: Buffer, purpose: 'oidc' | 'data' | 'index'): Buffer {
	return createHmac('sha256', key)
		.update('huron-web v1 ' + purpose)
		.digest();
}

/**
 * A demoted primary may still return stale GETs to an existing connection. Require write
 * access inside the same script as the read. NX limits actual probe writes to one per
 * deployment per 30 seconds. The probe never touches a session or extends its TTL.
 */
const PRIMARY_GET = `
redis.call('SET', KEYS[2], '1', 'NX', 'PX', 30000)
return redis.call('GET', KEYS[1])
`;

/**
 * One atomic mutation per sign-in or revocation. The subject index holds at most ten keys,
 * in creation order. The other two indexes tally live sessions and users by expiration.
 * Record keys also expire independently. The script runs on the primary, never a replica.
 */
const MUTATE = `
local record, live, owned, users, sequence, previous, previousOwner = unpack(KEYS)
local operation, expires, payload = unpack(ARGV)
local clock = redis.call('TIME')
local now = clock[1] * 1000 + math.floor(clock[2] / 1000)
redis.call('ZREMRANGEBYSCORE', live, '-inf', now)
redis.call('ZREMRANGEBYSCORE', users, '-inf', now)
local retiring = {}
local function retire(key, owner)
	table.insert(retiring, key)
	redis.call('ZREM', owner, key)
	redis.call('ZREM', live, key)
end
local function prune(owner)
	for _, key in ipairs(redis.call('ZRANGE', owner, 0, -1)) do
		if not redis.call('ZSCORE', live, key) then redis.call('ZREM', owner, key) end
	end
end
local function refresh(owner)
	local latest = 0
	for _, key in ipairs(redis.call('ZRANGE', owner, 0, -1)) do
		latest = math.max(latest, tonumber(redis.call('ZSCORE', live, key)))
	end
	if latest > now then
		redis.call('PEXPIREAT', owner, latest)
		redis.call('ZADD', users, latest, owner)
	else
		redis.call('ZREM', users, owner)
	end
end
prune(owned)
if operation == 'create' then
	if tonumber(expires) <= now then return -1 end
	local replacing = previous and redis.call('ZSCORE', live, previous)
	if not replacing and redis.call('ZCARD', owned) < 10 and redis.call('ZCARD', live) >= 10000 then return 0 end
	if not redis.call('SET', record, payload, 'PXAT', expires, 'NX') then return -2 end
	redis.call('ZADD', live, expires, record)
	redis.call('ZADD', owned, redis.call('INCR', sequence), record)
	if previous then
		retire(previous, previousOwner)
		if previousOwner ~= owned then
			prune(previousOwner)
			refresh(previousOwner)
		end
	end
	if redis.call('ZCARD', owned) > 10 then retire(redis.call('ZRANGE', owned, 0, 0)[1], owned) end
else
	retire(record, owned)
end
refresh(owned)
-- Script errors do not roll back earlier commands. Delete old credentials last.
if #retiring > 0 then redis.call('DEL', unpack(retiring)) end
return 1
`;

/** Encrypted records on a dedicated Valkey primary. Only keyed digests appear in its indexes. */
export class ValkeySessions implements SessionBackend {
	readonly #client: SessionCommands;
	readonly #key: Buffer;
	readonly #index: Buffer;
	readonly #prefix: string;

	constructor(client: SessionCommands, key: Buffer) {
		this.#client = client;
		this.#key = sessionKey(key, 'data');
		this.#index = sessionKey(key, 'index');
		this.#prefix = 'huron:web:v1:' + this.#digest('deployment').slice(0, 24) + ':';
	}

	async create(session: NewSession, previousId?: string): Promise<CreatedSession> {
		const now = Date.now();
		const expires = Date.parse(session.tokenExpiresAt) - EXPIRY_MARGIN_MS;
		if (!Number.isFinite(expires) || expires <= now) throw new SessionError('expired');
		const id = randomBytes(32).toString('base64url');
		const keys = this.#keys(id, session.subject);
		if (previousId) {
			const previous = await this.load(previousId);
			if (previous) keys.push(this.#record(previousId), this.#owner(previous.user.subject));
		}
		const iv = randomBytes(12);
		const cipher = createCipheriv('aes-256-gcm', this.#key, iv);
		cipher.setAAD(Buffer.from(keys[0]));
		const body = JSON.stringify({
			token: session.huronToken,
			subject: session.subject,
			name: session.name,
			groups: session.groups,
			expiresAt: new Date(expires).toISOString(),
			signedInAt: new Date(now).toISOString()
		});
		const payload = Buffer.concat([
			iv,
			cipher.update(body),
			cipher.final(),
			cipher.getAuthTag()
		]).toString('base64url');
		const result = await this.#client.command(
			'EVAL',
			MUTATE,
			String(keys.length),
			...keys,
			'create',
			String(expires),
			payload
		);
		if (result === -1) throw new SessionError('expired');
		if (result === 0) throw new SessionError('capacity');
		if (result !== 1) throw new SessionUnavailable();
		return { id, maxAgeSeconds: Math.max(1, Math.floor((expires - now) / 1000)) };
	}

	async load(id: string): Promise<ActiveSession | undefined> {
		if (!/^[A-Za-z0-9_-]{43}$/.test(id)) return;
		const key = this.#record(id);
		const payload = await this.#read(key);
		if (payload === null) return;
		try {
			if (typeof payload !== 'string') throw new SessionUnavailable();
			const bytes = Buffer.from(payload, 'base64url');
			const decipher = createDecipheriv('aes-256-gcm', this.#key, bytes.subarray(0, 12));
			decipher.setAAD(Buffer.from(key));
			decipher.setAuthTag(bytes.subarray(-16));
			const data = Buffer.concat([decipher.update(bytes.subarray(12, -16)), decipher.final()]);
			const fields = new JsonFields(parseJson(data.toString('utf8')), 'session');
			const expiresAt = fields.string('expiresAt');
			if (!(Date.parse(expiresAt) > Date.now())) return;
			return {
				token: fields.string('token'),
				user: {
					subject: fields.string('subject'),
					name: fields.string('name'),
					groups: fields.strings('groups'),
					expiresAt,
					signedInAt: fields.string('signedInAt')
				}
			};
		} catch {
			throw new SessionUnavailable();
		}
	}

	async delete(id: string): Promise<void> {
		const session = await this.load(id);
		if (!session) return;
		const result = await this.#client.command(
			'EVAL',
			MUTATE,
			'5',
			...this.#keys(id, session.user.subject),
			'delete'
		);
		if (result !== 1) throw new SessionUnavailable();
	}

	async counts(): Promise<SessionCounts> {
		const now = '(' + Date.now();
		const count = (key: string) => this.#client.command('ZCOUNT', this.#prefix + key, now, '+inf');
		const [sessions, users, writable] = await Promise.all([
			count('live'),
			count('users'),
			this.#read(this.#prefix + 'probe')
		]);
		if (typeof sessions !== 'number' || typeof users !== 'number' || writable !== '1')
			throw new SessionUnavailable();
		return { sessions, users };
	}

	#digest(value: string): string {
		return createHmac('sha256', this.#index).update(value).digest('base64url');
	}

	#record(id: string): string {
		return this.#prefix + 'id:' + this.#digest(id);
	}

	#read(key: string) {
		return this.#client.command('EVAL', PRIMARY_GET, '2', key, this.#prefix + 'probe');
	}

	#owner(subject: string): string {
		return this.#prefix + 'owner:' + this.#digest(subject);
	}

	#keys(id: string, subject: string): string[] {
		return [
			this.#record(id),
			this.#prefix + 'live',
			this.#owner(subject),
			this.#prefix + 'users',
			this.#prefix + 'sequence'
		];
	}
}
