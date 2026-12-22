// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	catalogFixture,
	fakeApi,
	jsonResponse,
	jsonTextResponse,
	pageFixture,
	problemResponse,
	connectionReset,
	schemaFixture,
	whoamiFixture,
	type FetchAnswer
} from '$lib/testing/api-fixtures';
import { serializePageData } from '$lib/testing/page-data';
import { signedInLoadEvent } from '$lib/testing/sessions';
import { hierarchyPage, actions } from './hierarchy';
import { assetPage, relate, publish, mappingPage } from './descriptions';
import type { SignedForm } from './asset-forms';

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
const id = '0192f2a4-0000-7000-8000-000000000401';
const cat = '/catalogs/sun';
const ns = cat + '/namespaces/data';
const info = cat + '/hierarchy?path=data';
const deployment = {
	modules: ['polaris'],
	authorization_mode: 'directory',
	organizations_managed: false,
	group_assignments: true,
	user_assignments: false,
	collection_files: false
};
const manager = {
	linked: true,
	can_manage: true,
	can_link: true,
	can_provision: true,
	native_enabled: true,
	provision_enabled: true
};
const reader = { ...manager, can_manage: false, can_link: false, can_provision: false };
const binding = {
	catalog_id: id,
	namespace_id: id,
	revision: 3,
	parent_revision: 1,
	state: 'unverified',
	target: {
		catalog: 'data',
		deployment: 'private',
		realm: 'local',
		namespace: ['x.y'],
		identity: '999999999999999999'
	}
};
const item = {
	id,
	revision: 3,
	state: 'pending',
	observed: 'unknown',
	kind: 'icechunk',
	name: 'Wind.1'
};
function tagged(tag = '"a1"', row: unknown = binding) {
	const response = jsonResponse(row);
	response.headers.set('etag', tag);
	return response;
}
function setup(query = '', overrides: Record<string, FetchAnswer> = {}) {
	const routes: Record<string, FetchAnswer> = {
		'/capabilities': jsonResponse(deployment),
		[info]: jsonResponse(manager),
		[ns + '/binding']: tagged(),
		[ns + '/assets?limit=20']: jsonResponse(pageFixture([])),
		[ns + '/provision?limit=20']: jsonResponse(pageFixture([])),
		[ns + '/provision/' + id]: jsonResponse(item),
		[ns + '/provision']: jsonResponse(item),
		...overrides
	};
	const { fetch, calls } = fakeApi(routes);
	vi.stubGlobal('fetch', fetch);
	const { event } = signedInLoadEvent({
		url: origin + ns + '/assets' + query,
		routeId: '/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets',
		params: { catalog: 'sun', path: 'data' }
	});
	const load = () => hierarchyPage(event);
	const writes = () => calls.filter((c) => c.init?.method !== 'GET');
	function post(
		action: keyof typeof actions,
		form: Record<string, string>,
		fields: Record<string, string> = {}
	) {
		const { action: _, ...signed } = form;
		const request = new Request(event.url, {
			method: 'POST',
			headers: { origin },
			body: new URLSearchParams({ ...signed, ...fields })
		});
		return actions[action]({ ...event, request, locals: { ...event.locals } });
	}
	return { load, writes, post, calls, routes };
}

describe('Polaris assets', () => {
	it('keeps opaque names, snapshot digits and private fields separate for readers', async () => {
		const { load, calls } = setup('?view=iceberg&name=Wind%2F1+%26+%23', {
			[info]: jsonResponse(reader),
			[cat + '/native/detail?kind=iceberg&path=data&name=Wind%2F1+%26+%23']: jsonResponse({
				name: 'Wind/1 & #',
				current_snapshot_id: '9223372036854775807',
				token: 'PRIVATE'
			})
		});
		const data = await load();
		expect(data.detail?.current_snapshot_id).toBe('9223372036854775807');
		expect(serializePageData(data).join()).not.toContain('PRIVATE');
		expect(calls.some((c) => c.url.endsWith('/binding'))).toBe(false);
	});
	it('preserves the original tag and sends no automatic retry', async () => {
		const { load, post, writes, routes } = setup('?view=requests');
		const { create } = await load();
		routes[ns + '/provision'] = connectionReset();
		const result = await post('provision', create!, { name: item.name, kind: item.kind });
		expect(writes()).toHaveLength(1);
		expect(new Headers(writes()[0].init?.headers).get('if-match')).toBe('"a1"');
		expect(result?.data).toMatchObject({ values: { name: item.name }, review: true });
	});
	it('keeps the draft when a parent link changes', async () => {
		const { load, post, writes, routes } = setup('?view=requests');
		const { create } = await load();
		routes[ns + '/binding'] = tagged('"b1"');
		const result = await post('provision', create!, { name: item.name, kind: item.kind });
		expect(result?.status).toBe(412);
		expect(result?.data.values.name).toBe(item.name);
		expect(writes()).toHaveLength(0);
	});
	it('refuses a signed form after a role change', async () => {
		const { load, post, writes, routes } = setup('?view=requests');
		const { create } = await load();
		routes[info] = jsonResponse(reader);
		await expect(
			post('provision', create!, { name: item.name, kind: item.kind })
		).rejects.toMatchObject({ status: 403 });
		expect(writes()).toHaveLength(0);
	});
	it('rejects stale registration forms after the operator disables provisioning', async () => {
		const { load, post, writes, routes } = setup('?view=requests');
		const { create } = await load();
		routes[info] = jsonResponse({ ...manager, provision_enabled: false });
		await expect(
			post('provision', create!, { name: item.name, kind: item.kind })
		).rejects.toMatchObject({ status: 409 });
		expect(writes()).toHaveLength(0);
	});
	it('keeps native reads and request history with provisioning disabled', async () => {
		const flags = { ...manager, provision_enabled: false };
		const name = { name: 'Wind.1' };
		const native = setup('?view=icechunk', {
			[info]: jsonResponse(flags),
			[cat + '/native?kind=icechunk&path=data&limit=20']: jsonResponse(pageFixture([name]))
		});
		expect(await native.load()).toMatchObject({ rows: { items: [name] }, create: null });
		const history = setup('?view=requests', {
			[info]: jsonResponse(flags),
			[ns + '/provision?limit=20']: jsonResponse(pageFixture([item]))
		});
		expect(await history.load()).toMatchObject({ requests: { items: [item] }, create: null });
	});
	it.each(['pending', 'blocked'])(
		'keeps %s requests read-only during suspension',
		async (state) => {
			const { load } = setup('?view=requests&request=' + id, {
				[info]: jsonResponse({ ...manager, provision_enabled: false }),
				[ns + '/provision/' + id]: jsonResponse({ ...item, state })
			});
			expect(await load()).toMatchObject({ selected: { state }, revise: null });
		}
	);
	it('retains local navigation when the live service is unavailable', async () => {
		const { load } = setup('?view=iceberg', {
			[info]: jsonResponse(reader),
			[cat + '/native?kind=iceberg&path=data&limit=20']: problemResponse(503, 'UNAVAILABLE')
		});
		expect(await load()).toMatchObject({ unavailable: true });
	});
});

describe('visible actions and pagination', () => {
	it.each([
		['pending', 'unknown', 'cancel'],
		['dispatched', 'unknown', undefined],
		['blocked', 'conflict', undefined],
		['blocked', 'missing', 'retry'],
		['cancelled', 'unknown', undefined],
		['applied', 'matched', undefined]
	])('exposes only a safe operation for %s with %s', async (state, observed, action) => {
		const { load } = setup('?view=requests&request=' + id, {
			[ns + '/provision/' + id]: jsonResponse({ ...item, state, observed })
		});
		const result = await load();
		expect(result.revise?.action).toBe(action);
		expect(result.create).toBeNull();
	});
	it('cannot submit a cancelled or substituted request for inspection', async () => {
		const path = ns + '/provision/' + id;
		const { load, routes, post, writes } = setup('?view=requests&request=' + id, {
			[path]: jsonResponse({ ...item, state: 'blocked' })
		});
		const { revise } = await load();
		await expect(post('retry', revise!, { subject: 'other' })).rejects.toMatchObject({
			status: 403
		});
		routes[path] = jsonResponse({ ...item, state: 'cancelled' });
		await expect(post('retry', revise!)).rejects.toMatchObject({ status: 409 });
		expect(writes()).toHaveLength(0);
	});
	it('retries only inspection, using the original binding tag', async () => {
		const path = ns + '/provision/' + id;
		const { load, post, writes } = setup('?view=requests&request=' + id, {
			[path]: jsonResponse({ ...item, state: 'blocked' }),
			[path + '/retry']: jsonResponse({ ...item, state: 'dispatched' })
		});
		const { revise } = await load();
		await expect(post('retry', revise!)).rejects.toMatchObject({ status: 303 });
		expect(writes()).toHaveLength(1);
		expect(writes()[0].url).toContain(path + '/retry');
		expect(new Headers(writes()[0].init?.headers).get('if-match')).toBe('"a1"');
	});
	it('prevents writes without confirmation or with another operation token', async () => {
		const { load, post, writes } = setup('?view=link');
		const { link } = await load();
		expect((await post('unlink', link!))?.status).toBe(422);
		await expect(post('link', link!)).rejects.toMatchObject({ status: 403 });
		expect(writes()).toHaveLength(0);
	});
	it('extends the exact parent path by one opaque component', async () => {
		const { load, post, writes } = setup('?view=link', {
			[cat + '/binding']: tagged(),
			[ns + '/binding']: (call) =>
				call.init?.method === 'GET'
					? tagged('"b2"', { ...binding, state: 'unlinked', target: null })
					: tagged()
		});
		const { link } = await load();
		await expect(post('link', link!, { component: 'a.b', identity: '009' })).rejects.toMatchObject({
			status: 303
		});
		expect(JSON.parse(String(writes()[0].init?.body))).toEqual({
			...binding.target,
			identity: '009',
			namespace: ['x.y', 'a.b']
		});
	});
	it('keeps local descriptions when the deployment disables Polaris', async () => {
		const { load, calls } = setup('', {
			'/capabilities': jsonResponse({ ...deployment, modules: ['raw'] }),
			[info]: jsonResponse({ ...manager, native_enabled: false, provision_enabled: false })
		});
		expect(await load()).toMatchObject({
			enabled: false,
			linked: true,
			create: null,
			link: null,
			descriptions: { items: [] }
		});
		expect(calls.some((c) => c.url.includes('/native'))).toBe(false);
	});
	it.each([{ linked: false }, { native_enabled: false }])(
		'skips a disabled or unlinked read for %o',
		async (flags) => {
			const { load, calls } = setup('?view=icechunk', {
				[info]: jsonResponse({ ...reader, ...flags })
			});
			expect((await load()).rows).toBeNull();
			expect(calls.some((c) => c.url.includes('/native'))).toBe(false);
		}
	);
	it('restarts an expired page with the same kind', async () => {
		const { load } = setup('?view=icechunk&cursor=used', {
			[cat + '/native?kind=icechunk&path=data&cursor=used&limit=20']: problemResponse(
				400,
				'INVALID_CURSOR'
			)
		});
		await expect(load()).rejects.toMatchObject({
			status: 303,
			location: ns + '/assets?view=icechunk&notice=page_expired'
		});
	});
	it('shows no management data after cross-organization denial', async () => {
		const { load, calls } = setup('?view=link', { [info]: problemResponse(404, 'NOT_FOUND') });
		await expect(load()).rejects.toMatchObject({ status: 404 });
		expect(calls.some((c) => c.url.includes('/binding'))).toBe(false);
	});
	it('bounds user metadata and passes no object with user-controlled keys to the serializer', async () => {
		const metadata = JSON.parse('{"__proto__":1,"title":"' + 'A'.repeat(700) + '"}');
		const asset = {
			id,
			kind: 'iceberg',
			namespace_id: id,
			catalog_id: id,
			revision: 3,
			level: 'Summary',
			reference: 'sum',
			metadata,
			mapping_id: id,
			created_by: 'alice',
			created_at: '2026-12-19'
		};
		const { load, post, writes } = setup('', {
			[ns + '/assets?limit=20']: jsonResponse(pageFixture([asset])),
			[ns + '/assets']: jsonResponse(asset)
		});
		const result = await load();
		expect(result.descriptions!.items[0].title!.length).toBeLessThanOrEqual(201);
		expect(serializePageData(result).join()).not.toContain('__proto__');
		const fields = {
			kind: 'iceberg',
			mapping: id,
			level: 'Summary',
			reference: 'sum',
			metadata: '[]'
		};
		expect((await post('describe', result.describe!, fields))?.status).toBe(422);
		await expect(
			post('describe', result.describe!, { ...fields, metadata: '{"title":"Sun"}' })
		).rejects.toMatchObject({ status: 303, location: '/assets/' + id + '?saved=1' });
		expect(JSON.parse(String(writes()[0].init?.body))).toMatchObject({
			namespace_id: id,
			revision: 3,
			metadata: { title: 'Sun' }
		});
	});
});

const target = '0192f2a4-0000-7000-8000-000000000402';
const source = '/assets/' + id;
const path = '/schemas/' + id;
const author = { id, created_by: 'alice', created_at: '2026-12-19' };
const mapping = {
	...author,
	version: 1,
	schema_id: id,
	fields: JSON.parse('{"__proto__":"concept"}')
};
const asset = {
	...author,
	catalog_id: id,
	namespace_id: id,
	revision: 3,
	kind: 'icechunk',
	level: 'Raw',
	reference: 'wind',
	metadata: JSON.parse('{"__proto__":{"bad":"key"}}'),
	mapping_id: id
};
const edge = {
	...author,
	relation: 'related',
	source_id: id,
	target_id: target,
	evidence: 'Shared source',
	source_mapping: mapping,
	target_mapping: mapping
};
function recordSetup(query = '', overrides: Record<string, FetchAnswer> = {}) {
	const routes: Record<string, FetchAnswer> = {
		[source]: jsonResponse(asset),
		[source + '/location']: jsonResponse({ catalog: 'sun', path: 'data' }),
		['/assets/' + target + '/location']: jsonResponse({ catalog: 'other', path: 'hidden' }),
		'/catalogs/sun': jsonResponse(catalogFixture({ id, name: 'sun' })),
		[info]: jsonResponse(manager),
		'/catalogs/other/hierarchy?path=hidden': jsonResponse(reader),
		[source + '/relationships?limit=20']: jsonResponse(pageFixture([edge])),
		['/relationships/' + id]: jsonResponse(edge),
		'/relationships': jsonResponse(edge),
		['/mappings/' + id]: jsonResponse(mapping),
		[path]: jsonResponse(schemaFixture({ id })),
		[path + '/mappings?limit=20']: jsonResponse(pageFixture([mapping])),
		[path + '/mappings']: jsonResponse({ ...mapping, version: 2 }),
		'/auth/whoami': jsonResponse(
			whoamiFixture({ roles: [{ scope: 'platform', role: 'platform_admin', scope_id: null }] })
		),
		...overrides
	};
	const { fetch, calls } = fakeApi(routes);
	vi.stubGlobal('fetch', fetch);
	const { event } = signedInLoadEvent({
		url: origin + source + query,
		routeId: '/(app)/assets/[id=uuid]',
		params: { id }
	});
	const writes = () => calls.filter((c) => c.init?.method !== 'GET');
	function post(form: SignedForm, values: Record<string, string>) {
		const { action, ...signed } = form;
		const request = new Request(event.url, {
			method: 'POST',
			headers: { origin },
			body: new URLSearchParams({ ...signed, ...values })
		});
		return (action === 'publish' ? publish : relate)({
			...event,
			locals: { ...event.locals },
			request
		});
	}
	return { event, writes, routes, post };
}
describe('local descriptive records', () => {
	it('displays the original captured digits for large integers', async () => {
		const { event } = recordSetup('', {
			[source]: jsonTextResponse(
				JSON.stringify(asset).replace('"bad":"key"', '"counter":9007199254740995')
			)
		});
		expect((await assetPage(event)).metadata).toContain('9007199254740995');
	});
	it('keeps exact mapping references and user keys outside the page objects', async () => {
		const { event } = recordSetup('?relationship=' + id);
		const result = await assetPage(event);
		expect(result.relationships[0].source_mapping.version).toBe(1);
		expect(result.metadata).toContain('__proto__');
		expect(result.mapping.fields).toContain('__proto__');
		expect(serializePageData(result)).toHaveLength(2);
	});
	it('rejects an unrelated relationship, even when it is visible elsewhere', async () => {
		const { event } = recordSetup('?relationship=' + id, {
			['/relationships/' + id]: jsonResponse({ ...edge, source_id: target })
		});
		await expect(assetPage(event)).rejects.toMatchObject({ status: 404 });
	});
	it('checks the role on the other catalog before writing any evidence', async () => {
		const { event, writes, post } = recordSetup();
		const result = await assetPage(event);
		await expect(
			post(result.assertion!, { target, relation: 'related', evidence: 'Shared source' })
		).rejects.toMatchObject({ status: 403 });
		expect(writes()).toHaveLength(0);
	});
	it('sends the original source, target, relation and evidence after both checks', async () => {
		const { event, writes, post } = recordSetup('', {
			'/catalogs/other/hierarchy?path=hidden': jsonResponse(manager)
		});
		const result = await assetPage(event);
		await expect(
			post(result.assertion!, { target, relation: 'related', evidence: 'Shared source' })
		).rejects.toMatchObject({ status: 303 });
		expect(JSON.parse(String(writes()[0].init?.body))).toEqual({
			source_id: id,
			target_id: target,
			relation: 'related',
			evidence: 'Shared source'
		});
	});
	it('keeps a stale mapping draft until the editor reviews the newer version', async () => {
		const { event, writes, routes, post } = recordSetup('?mapping=' + id);
		const result = await mappingPage(event);
		expect(serializePageData(result)).toHaveLength(2);
		routes[path + '/mappings?limit=20'] = jsonResponse(pageFixture([{ ...mapping, version: 2 }]));
		const document = '{"title":"one"}';
		const reply = await post(result.publish!, { document });
		expect(reply).toMatchObject({ status: 412, data: { review: true, values: { document } } });
		expect(writes()).toHaveLength(0);
	});
	it('publishes only a string mapping on the reviewed version', async () => {
		const { event, writes, post } = recordSetup();
		const result = await mappingPage(event);
		expect((await post(result.publish!, { document: '{"bad":0}' }))?.status).toBe(422);
		await expect(
			post(result.publish!, { document: '{"__proto__":"concept"}' })
		).rejects.toMatchObject({ status: 303 });
		expect(JSON.parse(String(writes()[0].init?.body))).toEqual({
			expected_version: 1,
			fields: mapping.fields
		});
	});
});
