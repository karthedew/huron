// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fakeApi, jsonResponse, problemResponse, whoamiFixture } from '$lib/testing/api-fixtures';
import { serializePageData } from '$lib/testing/page-data';
import { signedInLoadEvent } from '$lib/testing/sessions';
import { load } from './+page.server';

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
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	globalThis.huronWebSessions?.stop();
	globalThis.huronWebSessions = undefined;
});

function visit(answer: Response, organization?: string) {
	vi.stubGlobal('fetch', fakeApi({ '/auth/whoami': answer }).fetch);
	const { event } = signedInLoadEvent({
		url: 'http://localhost:4173/admin',
		routeId: '/(app)/admin',
		params: {},
		cookies: organization ? { huron_org: organization } : {}
	});
	return load(event);
}

describe('/admin load', () => {
	it.each(['helio', undefined])(
		'keeps the administrator’s remembered organization (%s)',
		async (name) => {
			const account = whoamiFixture({
				roles: [{ role: 'platform_admin', scope: 'platform', scope_id: null }]
			});
			const data = await visit(jsonResponse(account), name);
			expect(data).toEqual({ organization: name ?? null });
			expect(serializePageData(data).join('')).not.toContain('huron-token');
		}
	);

	it('forbids direct visits without a platform grant, including organization administrators', async () => {
		const role = { role: 'org_admin', scope: 'organization', scope_id: 'o-geo' };
		const malformed = { role: 'platform_admin', scope: 'platform', scope_id: 'o-geo' };
		for (const roles of [[], [role], [malformed]]) {
			await expect(visit(jsonResponse(whoamiFixture({ roles })))).rejects.toMatchObject({
				status: 403
			});
		}
	});

	it('requires sign-in again for an expired session', async () => {
		await expect(visit(problemResponse(401, 'UNAUTHENTICATED'))).rejects.toMatchObject({
			status: 303,
			location: expect.stringContaining('/login')
		});
	});

	it('shows a service failure when the roles cannot be read', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => undefined);
		await expect(visit(problemResponse(503, 'UNAVAILABLE'))).rejects.toMatchObject({ status: 503 });
	});
});
