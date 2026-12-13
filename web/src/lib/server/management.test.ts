// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	catalogFixture,
	collectionFixture,
	fakeApi,
	jsonResponse,
	jsonTextResponse,
	organizationFixture,
	pageFixture,
	problemResponse,
	schemaFixture,
	whoamiFixture,
	type FetchAnswer
} from '$lib/testing/api-fixtures';
import { serializePageData } from '$lib/testing/page-data';
import { signedInLoadEvent } from '$lib/testing/sessions';
import { managementView, applyManagement } from './management';

vi.mock('$app/paths', () => ({ base: '' }));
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
	globalThis.huronWebSessions?.stop();
	globalThis.huronWebSessions = undefined;
});

const origin = 'http://localhost:4173';
const org = organizationFixture();
const registry = '/organizations/helio/schemas';
const platform = schemaFixture();
const local = schemaFixture({
	scope: 'organization',
	organization_id: org.id,
	id: '0192f2a4-0000-7000-8000-000000000202'
});
const base = { ...local, id: '0192f2a4-0000-7000-8000-000000000203', name: 'solar' };
const child = {
	...local,
	id: '0192f2a4-0000-7000-8000-000000000204',
	name: 'wind',
	version: 3,
	extends_id: base.id
};
const latest = registry + '?limit=1&name=wind&latest=true';
const exact =
	'{"type":"object","properties":{"__proto__":{"type":"integer","maximum":9223372036854775807}}}';
const input = { name: child.name, inheritance: 'extend', parent: base.id, document: exact };
const preview = {
	latest_id: child.id,
	comparison: { previous: 3, current: 4, truncated: false, items: [] },
	pins: 2,
	catalogs: 4,
	children: 3
};

function tagged(value: unknown) {
	const response = jsonResponse(value);
	response.headers.set('etag', '"1"');
	return response;
}

function setup(overrides: Record<string, FetchAnswer> = {}, url = 'schema?org=helio&series=wind') {
	const routes: Record<string, FetchAnswer> = {
		'/auth/whoami': jsonResponse(
			whoamiFixture({
				roles: [{ role: 'org_admin', scope: 'organization', scope_id: org.id }]
			})
		),
		'/organizations/helio': tagged(org),
		[registry + '?limit=50']: jsonResponse(pageFixture([local, base, child])),
		[latest]: jsonTextResponse(
			JSON.stringify(pageFixture([child])).replace(JSON.stringify(child.document), exact)
		),
		[registry + '/preview']: jsonTextResponse(
			JSON.stringify({ ...preview, resolved: null }).replace(
				'"resolved":null',
				'"resolved":' + exact
			)
		),
		[registry]: jsonResponse({ ...child, version: 4 }),
		...overrides
	};
	const { fetch, calls } = fakeApi(routes);
	vi.stubGlobal('fetch', fetch);
	const { event } = signedInLoadEvent({
		url: origin + '/manage/' + url,
		routeId: '/(app)/manage/[task=segment]',
		params: { task: url.split('?')[0] }
	});
	const load = () => managementView(event);
	const writes = () => calls.filter((call) => call.init?.method !== 'GET');
	function post(
		{ id, csrf, tag }: Awaited<ReturnType<typeof load>>,
		fields: Record<string, string>
	) {
		const request = new Request(event.url, {
			method: 'POST',
			headers: { origin },
			body: new URLSearchParams({ id, csrf, tag, ...fields })
		});
		return applyManagement({ ...event, request, locals: { ...event.locals } });
	}
	return { routes, calls, writes, load, post };
}

describe('access management', () => {
	it('rechecks platform access before reading any grants or saving a signed form', async () => {
		const { load, post, routes, calls, writes } = setup(
			{
				'/auth/whoami': jsonResponse(
					whoamiFixture({ roles: [{ role: 'platform_admin', scope: 'platform', scope_id: null }] })
				),
				'/platform/grants': jsonResponse({ ldap_groups: ['operators'] })
			},
			'access'
		);
		const data = await load();
		expect(data.roles).toEqual(['platform_admin']);
		routes['/auth/whoami'] = jsonResponse(
			whoamiFixture({ roles: [{ role: 'org_admin', scope: 'organization', scope_id: org.id }] })
		);
		await expect(
			post(data, { change: 'grant', source: 'group', role: 'platform_admin', subject: 'editors' })
		).rejects.toMatchObject({ status: 403 });
		expect(calls.filter((c) => c.url.endsWith('/platform/grants'))).toHaveLength(1);
		expect(writes()).toEqual([]);
	});

	it.each(['org_admin', 'platform_admin'])(
		'prevents an organization administrator from assigning %s',
		async (role) => {
			const { load, post, writes } = setup(
				{
					'/auth/whoami': jsonResponse(
						whoamiFixture({
							authorization_mode: 'internal',
							roles: [{ role: 'org_admin', scope: 'organization', scope_id: org.id }]
						})
					)
				},
				'access?org=helio'
			);
			const data = await load();
			expect(data.roles).toEqual(['contributor', 'reader']);
			await expect(
				post(data, { change: 'grant', source: 'user', role, subject: whoamiFixture().user_id! })
			).rejects.toMatchObject({ status: 400 });
			expect(writes()).toEqual([]);
		}
	);
});

describe('organization publication', () => {
	it('validates exact authored values and the selected parent without reviewing or publishing', async () => {
		const { load, post, writes } = setup({ [registry + '/validate']: jsonTextResponse(exact) });
		const data = await load();
		const result = await post(data, { ...input, validate: 'yes' });
		expect(result).toMatchObject({
			validated: true,
			values: input,
			review: null,
			confirmation: ''
		});
		expect(serializePageData(result).join('')).toContain('9223372036854775807');
		expect(writes()).toHaveLength(1);
		expect(writes()[0].url).toMatch(/\/schemas\/validate$/);
		expect(writes()[0].init?.body).toContain(exact);
		expect(JSON.parse(String(writes()[0].init?.body)).extends_id).toBe(base.id);
		await expect(
			post(data, { ...input, validate: 'yes', confirmation: 'forged' })
		).rejects.toMatchObject({ status: 400 });
		expect(writes()).toHaveLength(1);
	});

	it.each(['validate', 'preview'])(
		'reports the invalid keyword for %s without returning API text',
		async (step) => {
			const document = '{"type":"object","required":false}';
			const { load, post, writes } = setup({
				[registry + '/' + step]: problemResponse(422, 'SCHEMA_INVALID', {
					problems: [{ path: '/required', rule: 'type', message: 'private metadata' }]
				})
			});
			const draft = { ...input, document };
			const result = await post(
				await load(),
				step === 'validate' ? { ...draft, validate: 'yes' } : draft
			);
			expect(result).toMatchObject({
				status: 422,
				data: {
					values: draft,
					review: null,
					confirmation: '',
					problems: [
						{ path: '/required', message: expect.stringContaining('array of unique field names') }
					]
				}
			});
			expect(JSON.stringify(result)).not.toMatch(/private metadata|the API explains/);
			expect(writes()).toHaveLength(1);
		}
	);

	it('keeps the exact authored document, proposed comparison and usage separate from publishing', async () => {
		const { load, post, writes } = setup();
		const data = await load();
		expect(data.latest).toMatchObject({ name: 'wind', parent: base.id, version: 3 });
		expect(data.latest?.document).toContain('9223372036854775807');
		expect(data.query).toBe('org=helio&series=wind');
		serializePageData(data);
		const result = await post(data, input);
		expect(result).toMatchObject({ review: preview, values: input });
		if (!('review' in result) || !result.review) throw new Error('Expected a preview');
		expect(result.review.resolved.json).toContain('9223372036854775807');
		serializePageData(result);
		expect(writes()).toHaveLength(1);
		expect(writes()[0].url).toMatch(/\/schemas\/preview$/);
		expect(writes()[0].init?.body).toContain(exact);
		expect(JSON.parse(String(writes()[0].init?.body))).toMatchObject({
			name: 'wind',
			expected_version: 3,
			extends_id: base.id
		});
		const confirmed = { ...input, confirmation: result.confirmation };
		await expect(post(data, { ...confirmed, edit: 'yes' })).resolves.toMatchObject({
			review: null,
			values: input
		});
		for (const change of [
			{ document: '{"type":"object"}' },
			{ parent: local.id },
			{ inheritance: 'base' }
		]) {
			await expect(post(data, { ...confirmed, ...change })).resolves.toMatchObject({ status: 422 });
		}
		await expect(post(data, { ...confirmed, name: 'solar' })).rejects.toMatchObject({
			status: 400
		});
		expect(writes()).toHaveLength(1);
		await expect(post(data, confirmed)).rejects.toMatchObject({
			status: 303,
			location: '/schemas/' + child.id + '?organization=helio'
		});
		expect(writes()).toHaveLength(2);
		expect(writes()[1].url).toMatch(/\/schemas$/);
		expect(writes()[1].init?.body).toBe(writes()[0].init?.body);
	});

	it('retains edits on a stale review, including a race during the final API request', async () => {
		const { load, post, writes, routes } = setup({
			[registry]: problemResponse(412, 'VERSION_CONFLICT')
		});
		const data = await load();
		const result = await post(data, input);
		if (!('review' in result) || !result.review) throw new Error('Expected a preview');
		const confirmed = { ...input, confirmation: result.confirmation };
		const stale = { status: 412, data: { review: null, confirmation: '', values: input } };
		await expect(post(data, confirmed)).resolves.toMatchObject(stale);
		routes[latest] = jsonResponse(pageFixture([{ ...child, version: 4 }]));
		await expect(post(data, confirmed)).resolves.toMatchObject(stale);
		expect(writes()).toHaveLength(2);
	});

	it('starts an independent series at zero and ignores an unselected parent', async () => {
		const { post, load, writes } = setup(
			{
				[registry + '?limit=50']: jsonResponse(pageFixture([])),
				'/platform/schemas?limit=50': jsonResponse(pageFixture([platform])),
				[registry + '/preview']: jsonResponse({
					latest_id: null,
					resolved: { type: 'object' },
					comparison: { current: 1, previous: null, items: [], truncated: false },
					catalogs: 0,
					children: 0,
					pins: 0
				})
			},
			'schema?org=helio'
		);
		const data = await load();
		expect(data.latest).toBeNull();
		expect(data.options.map((o) => o.id)).toEqual([platform.id]);
		await expect(post(data, { ...input, inheritance: 'base' })).resolves.toMatchObject({
			review: { comparison: { current: 1 } }
		});
		expect(JSON.parse(String(writes()[0].init?.body))).toMatchObject({
			expected_version: 0,
			extends_id: null
		});
	});

	it('keeps local bases and descendants, hides shared lineage and finds the exact parent beyond the first page', async () => {
		const legacy = {
			...child,
			id: '0192f2a4-0000-7000-8000-000000000206',
			extends_id: platform.id
		};
		const { load, post, writes } = setup({
			[registry + '?limit=50']: jsonResponse(pageFixture([legacy, child, base], 'cursor')),
			[registry + '?limit=1&name=huron-base&latest=true']: jsonResponse(pageFixture([local])),
			[latest]: jsonResponse(pageFixture([{ ...child, extends_id: 'older' }])),
			'/schemas/older': jsonResponse({ ...local, id: 'older', name: 'older' })
		});
		const data = await load();
		expect(data.more).toBe(true);
		expect(data.options.map((o) => o.id)).toEqual(['older', local.id, child.id, base.id]);
		await post(data, { ...input, parent: 'other', versionId: local.id });
		expect(JSON.parse(String(writes()[0].init?.body))).toMatchObject({ extends_id: local.id });
	});

	it('refuses an unknown series, unavailable role or invalid form before publication', async () => {
		const { post, load, writes, routes } = setup();
		const data = await load();
		const invalidFields: Record<string, string>[] = [
			{ parent: '' },
			{ parent: 'wrong' },
			{ document: '[' },
			{ document: '[]' },
			{ confirmation: 'forged' }
		];
		for (const invalid of invalidFields) {
			await expect(post(data, { ...input, ...invalid })).resolves.toMatchObject({ status: 422 });
		}
		await expect(post(data, { ...input, expected_version: '5' })).rejects.toMatchObject({
			status: 400
		});
		await expect(post(data, { ...input, document: 'a'.repeat(65537) })).rejects.toMatchObject({
			status: 413
		});
		routes[latest] = jsonResponse(pageFixture([]));
		await expect(post(data, input)).rejects.toMatchObject({ status: 404 });
		routes['/auth/whoami'] = jsonResponse(whoamiFixture());
		await expect(post(data, input)).rejects.toMatchObject({ status: 403 });
		expect(writes()).toHaveLength(0);
	});

	it('blocks an oversized source instead of publishing shortened text', async () => {
		const { load, post } = setup({
			[latest]: jsonResponse(pageFixture([{ ...child, document: { title: 'x'.repeat(65537) } }]))
		});
		const data = await load();
		expect(data.latest?.document).toBeNull();
		await expect(post(data, input)).rejects.toMatchObject({ status: 413 });
	});

	it('limits version choices for assignment and pinning without dropping an existing assignment', async () => {
		for (const url of [
			'assign?catalog=heliophysics',
			'pin?catalog=heliophysics&identifier=fields.record'
		]) {
			const { load, post, writes } = setup(
				{
					'/catalogs/heliophysics': tagged(catalogFixture()),
					'/catalogs/heliophysics/collections/fields.record': tagged(
						collectionFixture({ schema_id: platform.id })
					),
					['/schemas/' + platform.id]: jsonResponse(platform)
				},
				url
			);
			const data = await load();
			expect(data.options.map((o) => o.id)).toEqual([platform.id, local.id, base.id, child.id]);
			await expect(post(data, { schema: 'other', versionId: '' })).resolves.toMatchObject({
				status: 422
			});
			expect(writes()).toHaveLength(0);
		}
	});
});
