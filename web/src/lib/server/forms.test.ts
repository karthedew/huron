// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest';
import { signedInLoadEvent } from '$lib/testing/sessions';
import { formToken, submission } from './forms';

const origin = 'http://localhost:4173';
vi.mock('$env/dynamic/private', () => ({
	env: {
		ORIGIN: 'http://localhost:4173',
		HURON_API_URL: 'http://127.0.0.1:8197',
		HURON_WEB_OIDC_ISSUER: 'http://127.0.0.1:8199',
		HURON_WEB_OIDC_CLIENT_ID: 'huron-web'
	}
}));
vi.mock('$app/environment', () => ({
	dev: false,
	browser: false,
	building: false,
	version: 'test'
}));
afterEach(() => {
	globalThis.huronWebSessions?.stop();
	globalThis.huronWebSessions = undefined;
});
function signedIn() {
	return signedInLoadEvent({ url: origin + '/catalogs/sun/settings', routeId: null, params: {} })
		.event;
}
it('binds one operation to this route, session, identifier and version', async () => {
	const event = signedIn();
	const csrf = formToken(event, 'edit', 'abc', '"1"');
	function post(session = event, extra: string[][] = [], from = origin, action = 'edit') {
		const body = new URLSearchParams([
			['csrf', csrf],
			['id', 'abc'],
			['tag', '"1"'],
			['name', 'Solar'],
			...extra
		]);
		const request = new Request(event.url, { method: 'POST', headers: { origin: from }, body });
		return submission({ ...session, request }, action, ['name'], ['id', 'tag']);
	}
	await expect(post()).resolves.toMatchObject({ name: 'Solar' });
	await expect(post(signedIn())).rejects.toMatchObject({ status: 403 });
	await expect(post(event, [], 'https://example.org')).rejects.toMatchObject({ status: 403 });
	await expect(post(event, [], origin, 'delete')).rejects.toMatchObject({ status: 403 });
	for (const key of ['tag', 'name', 'schema_id', '__proto__']) {
		await expect(post(event, [[key, 'x']])).rejects.toMatchObject({ status: 400 });
	}
	await expect(
		post({ ...event, url: new URL(origin + '/catalogs/moon/settings') })
	).rejects.toMatchObject({ status: 403 });
});
