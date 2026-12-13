import { timingSafeEqual } from 'node:crypto';
import { isHttpError, isRedirect, json, type Handle } from '@sveltejs/kit';
import type { Config } from './config';
import { sessionsFor } from './session-provider';
import { SessionUnavailable } from './valkey';

const bounds = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, Infinity];
const timings = new Map<string, { count: number; sum: number; buckets: number[] }>();
const requests = new Map<string, number>();
let concurrent = 0;

/** Fixed operation names only. Never label a series with a path, identity or query. */
function operation(method: string, path: string): string {
	switch (path) {
		case '/auth/login':
			return 'login';
		case '/auth/callback':
			return 'callback';
		case '/logout':
			return 'logout';
		case '/search':
			return 'search';
		case '/search/all/suggestions':
			return 'suggest';
		default:
			return method === 'POST' ? 'edit' : 'page';
	}
}

/** Observe until SvelteKit returns the response. Stream transfer time is excluded. */
export function measured(handle: Handle): Handle {
	return async (args) => {
		const { event } = args;
		const name = operation(event.request.method, event.url.pathname);
		const start = performance.now();
		let status = 500;
		concurrent++;
		try {
			const response = await handle(args);
			status = response.status;
			return response;
		} catch (failure) {
			if (isHttpError(failure) || isRedirect(failure)) status = failure.status;
			throw failure;
		} finally {
			concurrent--;
			const key = 'operation="' + name + '",status="' + Math.trunc(status / 100) + 'xx"';
			requests.set(key, (requests.get(key) ?? 0) + 1);
			const elapsed = (performance.now() - start) / 1000;
			const record = timings.get(name) ?? { count: 0, sum: 0, buckets: bounds.map(() => 0) };
			record.count++;
			record.sum += elapsed;
			for (const [i, limit] of bounds.entries()) if (elapsed <= limit) record.buckets[i]++;
			timings.set(name, record);
		}
	};
}

/** Probe the configured session backend without creating a user session. */
export async function readiness(config: Config): Promise<Response> {
	try {
		await sessionsFor(config).counts();
		return json({ status: 'ok' });
	} catch (failure) {
		if (!(failure instanceof SessionUnavailable)) throw failure;
		return json({ status: 'unavailable' }, { status: 503 });
	}
}

/** A protected Prometheus scrape. Session counts are shared across Valkey replicas. */
export async function metrics(request: Request, config: Config): Promise<Response> {
	if (!config.metricsToken || request.method !== 'GET') return new Response(null, { status: 404 });
	const auth = Buffer.from(request.headers.get('authorization') ?? '');
	const expected = Buffer.from('Bearer ' + config.metricsToken);
	if (auth.length !== expected.length || !timingSafeEqual(auth, expected))
		return new Response(null, { status: 401 });
	const lines = [
		'# TYPE huron_web_requests_in_flight gauge',
		'huron_web_requests_in_flight ' + concurrent,
		'# TYPE huron_web_requests_total counter'
	];
	for (const [labels, value] of requests)
		lines.push('huron_web_requests_total{' + labels + '} ' + value);
	const metric = 'huron_web_request_duration_seconds';
	lines.push('# TYPE ' + metric + ' histogram');
	for (const [name, record] of timings) {
		const labels = 'operation="' + name + '"';
		for (const [i, bound] of bounds.entries()) {
			const le = Number.isFinite(bound) ? bound : '+Inf';
			lines.push(metric + '_bucket{' + labels + ',le="' + le + '"} ' + record.buckets[i]);
		}
		lines.push(
			metric + '_sum{' + labels + '} ' + record.sum,
			metric + '_count{' + labels + '} ' + record.count
		);
	}
	lines.push('# TYPE huron_web_session_store_up gauge');
	try {
		const { sessions, users } = await sessionsFor(config).counts();
		const labels = '{provider="' + config.sessions.provider + '"} ';
		lines.push(
			'huron_web_session_store_up 1',
			'# TYPE huron_web_sessions gauge',
			'huron_web_sessions' + labels + sessions,
			'# TYPE huron_web_session_users gauge',
			'huron_web_session_users' + labels + users
		);
	} catch (failure) {
		if (!(failure instanceof SessionUnavailable)) throw failure;
		lines.push('huron_web_session_store_up 0');
	}
	return new Response(lines.join('\n') + '\n', {
		headers: { 'content-type': 'text/plain; version=0.0.4; charset=utf-8' }
	});
}
