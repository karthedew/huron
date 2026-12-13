import { configuredDatalakeName } from '$lib/branding';
import { dev } from '$app/environment';
import { env } from '$env/dynamic/private';

/** A missing or invalid setting. The message names the variable, never its value. */
export class ConfigError extends Error {
	readonly variable: string;

	constructor(variable: string, problem: string) {
		super(`${variable} ${problem}`);
		this.name = 'ConfigError';
		this.variable = variable;
	}
}

export interface OidcSettings {
	/** The company IdP issuer without a trailing slash. */
	issuer: string;
	clientId: string;
	/** `null` for a public client. */
	clientSecret: string | null;
	scopes: string;
	/** Whether logout continues to the IdP's `end_session_endpoint`. */
	logout: boolean;
}

export interface ValkeySettings {
	provider: 'valkey';
	url: URL;
	key: Buffer;
	timeoutMs: number;
}

export interface Config {
	sessions: { provider: 'memory' } | ValkeySettings;
	metricsToken: string | null;
	/** The public origin, e.g. `https://huron.example.org`; `null` in `vite dev`. */
	origin: string | null;
	/** The API origin; the client appends `/api/v1`. */
	apiUrl: string;
	oidc: OidcSettings;
	apiTimeoutMs: number;
	exchangeTimeoutMs: number;
}

const DEFAULT_SCOPES = 'openid profile email';
const DEFAULT_TIMEOUT_MS = 10_000;
const MAX_TIMEOUT_MS = 600_000;
/** The API's own dependency errors must arrive before the web gives up on an exchange. */
const MIN_EXCHANGE_TIMEOUT_MS = 35_000;

/** Parse the web's settings; an empty string counts as unset. */
export function parseConfig(
	source: Record<string, string | undefined>,
	options: { dev: boolean }
): Config {
	const read = (name: string): string | undefined => {
		const value = source[name];
		return value === undefined || value === '' ? undefined : value;
	};
	const required = (name: string): string => {
		const value = read(name);
		if (value === undefined) throw new ConfigError(name, 'is required');
		return value;
	};

	const origin = options.dev ? null : httpOrigin('ORIGIN', required('ORIGIN'));
	const apiTimeoutMs = timeout('HURON_WEB_API_TIMEOUT_MS', read('HURON_WEB_API_TIMEOUT_MS'));
	const clientSecret = read('HURON_WEB_OIDC_CLIENT_SECRET') ?? null;
	return {
		origin,
		sessions: sessionSettings(read, required),
		metricsToken: read('HURON_WEB_METRICS_TOKEN') ?? null,
		apiUrl: httpOrigin('HURON_API_URL', required('HURON_API_URL')),
		oidc: {
			issuer: issuer('HURON_WEB_OIDC_ISSUER', required('HURON_WEB_OIDC_ISSUER')),
			clientId: plainText('HURON_WEB_OIDC_CLIENT_ID', required('HURON_WEB_OIDC_CLIENT_ID')),
			clientSecret,
			scopes: scopes('HURON_WEB_OIDC_SCOPES', read('HURON_WEB_OIDC_SCOPES') ?? DEFAULT_SCOPES),
			logout: flag('HURON_WEB_OIDC_LOGOUT', read('HURON_WEB_OIDC_LOGOUT') ?? 'true')
		},
		apiTimeoutMs,
		exchangeTimeoutMs: Math.max(MIN_EXCHANGE_TIMEOUT_MS, 3 * apiTimeoutMs)
	};
}

let memo: Config | undefined;

/** The settings of this process, read from `$env/dynamic/private` at first use. */
export function getConfig(): Config {
	if (!memo && configuredDatalakeName() === null) {
		throw new ConfigError(
			'PUBLIC_DATALAKE_NAME',
			'must contain 1 to 80 characters without controls or angle brackets'
		);
	}
	memo ??= parseConfig(env, { dev });
	return memo;
}

/** Forget the memoized settings so the next `getConfig()` reads the environment again. */
export function resetConfig(): void {
	memo = undefined;
}

/** The origin browsers use: `ORIGIN`, or the request's own origin in `vite dev`. */
export function publicOrigin(config: Config, url: URL): string {
	return config.origin ?? url.origin;
}

function httpUrl(name: string, value: string): URL {
	if (/\s/.test(value)) throw new ConfigError(name, 'must not contain whitespace');
	let url: URL;
	try {
		url = new URL(value);
	} catch {
		throw new ConfigError(name, 'must be an absolute http(s) URL');
	}
	if (url.protocol !== 'http:' && url.protocol !== 'https:') {
		throw new ConfigError(name, 'must be an absolute http(s) URL');
	}
	if (url.username || url.password) throw new ConfigError(name, 'must not contain credentials');
	if (url.search || url.hash || value.includes('?') || value.includes('#')) {
		throw new ConfigError(name, 'must not have a query or fragment');
	}
	return url;
}

function httpOrigin(name: string, value: string): string {
	const url = httpUrl(name, value);
	if (url.pathname !== '/') throw new ConfigError(name, 'must be an origin without a path');
	return url.origin;
}

function issuer(name: string, value: string): string {
	httpUrl(name, value);
	return value.replace(/\/+$/, '');
}

function plainText(name: string, value: string): string {
	if (/[\s\p{Cc}]/u.test(value)) {
		throw new ConfigError(name, 'must not contain whitespace or control characters');
	}
	return value;
}

function scopes(name: string, value: string): string {
	const list = value.split(/\s+/).filter(Boolean);
	if (!list.includes('openid')) throw new ConfigError(name, 'must include openid');
	return list.join(' ');
}

function flag(name: string, value: string): boolean {
	if (value === 'true') return true;
	if (value === 'false') return false;
	throw new ConfigError(name, 'must be true or false');
}

function timeout(name: string, value: string | undefined): number {
	if (value === undefined) return DEFAULT_TIMEOUT_MS;
	const parsed = /^\d+$/.test(value) ? Number(value) : Number.NaN;
	if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > MAX_TIMEOUT_MS) {
		throw new ConfigError(
			name,
			`must be a whole number of milliseconds from 1 to ${MAX_TIMEOUT_MS}`
		);
	}
	return parsed;
}

function sessionSettings(
	read: (name: string) => string | undefined,
	required: (name: string) => string
): Config['sessions'] {
	const provider = read('HURON_WEB_SESSION_PROVIDER') ?? 'memory';
	if (provider === 'memory') {
		if (read('HURON_WEB_SESSION_URL') || read('HURON_WEB_SESSION_KEY')) {
			throw new ConfigError('HURON_WEB_SESSION_PROVIDER', 'must be valkey for shared sessions');
		}
		return { provider };
	}
	if (provider !== 'valkey')
		throw new ConfigError('HURON_WEB_SESSION_PROVIDER', 'must be memory or valkey');
	const key = required('HURON_WEB_SESSION_KEY');
	if (!/^[a-fA-F0-9]{64}$/.test(key)) {
		throw new ConfigError('HURON_WEB_SESSION_KEY', 'must contain exactly 64 hexadecimal digits');
	}
	const address = required('HURON_WEB_SESSION_URL');
	let url: URL;
	try {
		url = new URL(address);
		if (
			!['redis:', 'rediss:'].includes(url.protocol) ||
			!url.hostname ||
			url.port === '0' ||
			(url.username && !url.password) ||
			/\s|[?#]/.test(address) ||
			!['', '/', '/0'].includes(url.pathname)
		)
			throw new Error();
		decodeURIComponent(url.username);
		decodeURIComponent(url.password);
		decodeURIComponent(url.hostname);
	} catch {
		throw new ConfigError(
			'HURON_WEB_SESSION_URL',
			'must be a redis or rediss URL for database zero'
		);
	}
	return {
		provider,
		url,
		key: Buffer.from(key, 'hex'),
		timeoutMs: timeout(
			'HURON_WEB_SESSION_TIMEOUT_MS',
			read('HURON_WEB_SESSION_TIMEOUT_MS') ?? '1000'
		)
	};
}
