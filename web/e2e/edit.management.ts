import { expect } from '@playwright/test';
import { signIn, stack, test } from './support/harness.ts';
import { huronToken } from './support/seed.mjs';

async function setup(name: string) {
	const token = await huronToken({ apiUrl: stack.apiUrl, issuer: stack.issuer }, 'alice');
	async function call(method: string, path: string, body?: unknown, version?: string) {
		const res = await fetch(stack.apiUrl + '/api/v1/' + path, {
			method,
			headers: {
				authorization: 'Bearer ' + token,
				'content-type': 'application/json',
				...(version ? { 'if-match': version } : {})
			},
			body: JSON.stringify(body)
		});
		expect(res.ok, path + ' ' + res.status).toBeTruthy();
		return res.json();
	}
	await call('POST', 'organizations', { name });
	await call('POST', 'organizations/' + name + '/catalogs', {
		name,
		display_name: 'Solar observations'
	});
	await call('POST', 'catalogs/' + name + '/namespaces', {
		name: 'fields',
		collections_allowed: true
	});
	const record = await call('POST', 'catalogs/' + name + '/namespaces/fields/collections', {
		name: 'run042',
		metadata: {
			title: 'Fields',
			description: 'Measurements from Parker Solar Probe',
			instrument: 'SWEAP'
		}
	});
	return { call, record };
}

test('two writers can review a conflict without losing the other change', async ({ page }) => {
	const { call, record } = await setup('editor');
	const path = '/catalogs/editor/collections/fields.run042/metadata';
	await signIn(page, 'alice', { returnTo: path });
	await page.getByRole('link', { name: 'Edit metadata' }).click();
	const title = page.getByRole('textbox', { name: 'Title' });
	await title.fill('Solar wind');
	await call(
		'PATCH',
		'collections/' + record.id,
		{ metadata: { description: 'Fresh description' } },
		'"1"'
	);
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(page.getByRole('alert')).toContainText('Someone saved');
	await expect(title).toHaveValue('Solar wind');
	await expect(page.getByRole('textbox', { name: 'Description' })).toHaveValue('Fresh description');
	await page.getByRole('checkbox', { name: 'I reviewed the current values' }).check();
	await page.getByRole('button', { name: 'Save changes' }).click();
	await expect(page.getByText('Changes saved', { exact: true })).toBeVisible();
	const current = await call('GET', 'collections/' + record.id);
	expect(current.metadata).toEqual({
		title: 'Solar wind',
		description: 'Fresh description',
		instrument: 'SWEAP'
	});
	expect(current.state).toBe('draft');
	expect(current.version).toBe(3);
});

test.describe('progressive enhancement', () => {
	test.use({ javaScriptEnabled: false });
	test('catalog cancellation and save work without JavaScript', async ({ page }) => {
		const { call } = await setup('manual');
		await signIn(page, 'alice', { returnTo: '/catalogs/manual' });
		await page.getByRole('link', { name: 'Edit catalog' }).click();
		await page.getByLabel('Display name').fill('Abandoned');
		await page.getByRole('link', { name: 'Cancel' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar observations');
		await page.getByRole('link', { name: 'Edit catalog' }).click();
		await page.getByLabel('Display name').fill('Parker Solar Probe');
		await page.getByRole('button', { name: 'Save changes' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Parker Solar Probe');
		expect((await call('GET', 'catalogs/manual')).name).toBe('manual');
	});

	test('an independent base supports empty metadata, search and a new version without scripts', async ({
		page
	}) => {
		const { call } = await setup('minimal');
		const path = 'organizations/minimal/schemas';
		await signIn(page, 'alice', { returnTo: '/manage/schema?org=minimal' });
		await page.getByLabel('Schema name').fill('simple');
		const doc = page.getByLabel('Schema document');
		const minimal = '{"type":"object"}';
		await doc.fill(minimal);
		await page.getByRole('button', { name: 'Review version' }).click();
		await expect(page.getByText('This schema names no fields.')).toBeVisible();
		await page.getByRole('button', { name: 'Publish version' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('simple v1');
		const first = (await call('GET', path)).items[0];
		await call('PUT', 'catalogs/minimal/schema', { schema_id: first.id });
		const empty = await call('POST', 'catalogs/minimal/namespaces/fields/collections', {
			name: 'sample',
			metadata: {}
		});
		await call('POST', 'collections/' + empty.id + '/activate', undefined, '"1"');
		await page.getByRole('link', { name: 'New version', exact: true }).click();
		expect(JSON.parse(await doc.inputValue())).toEqual(JSON.parse(minimal));
		await doc.fill('{"type":"object","properties":{"depth":{"type":"number"}}}');
		await page.getByRole('button', { name: 'Review version' }).click();
		await expect(page.getByText('/properties/depth', { exact: true })).toBeVisible();
		await page.getByRole('button', { name: 'Publish version' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('simple v2');
		await page.goto('/search?catalog=minimal&q=sample');
		await page.getByRole('list', { name: 'Results' }).getByRole('link').first().click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText(empty.identifier);
		await page.getByRole('link', { name: 'Schema', exact: true }).click();
		await expect(page.getByRole('link', { name: 'simple v1' })).toBeVisible();
	});
});

test('a manager creates the hierarchy, edits the organization and activates a draft', async ({
	page
}) => {
	test.setTimeout(60000);
	await signIn(page, 'alice', { returnTo: '/account' });
	const link = async (name: string) =>
		page.getByRole('link', { name, exact: true }).click({ timeout: 5000 });
	const submit = async (name: string) =>
		page.getByRole('button', { name, exact: true }).click({ timeout: 5000 });
	const create = async (kind: string, name: string) => {
		await link('New ' + kind);
		await page.getByLabel('Identifier').fill(name);
		await submit('Create ' + kind);
	};
	await create('organization', 'voyager');
	await link('Edit organization');
	await page.getByLabel('Display name').fill('Voyager science');
	await submit('Save changes');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Voyager science');
	await create('catalog', 'physics');
	await expect(page.getByRole('link', { name: 'New collection' })).toHaveCount(0);
	await create('namespace', 'fields');
	await expect(page.getByRole('link', { name: 'New collection' })).toHaveCount(0);
	await link('Namespace settings');
	await page.getByLabel('Allow collections').check();
	await submit('Save changes');
	await link('New collection');
	await page.getByLabel('Identifier').fill('mag');
	await page.getByRole('textbox', { name: 'Title', exact: true }).fill('Solar readings');
	await submit('Create draft');
	await link('Update fields');
	await page
		.getByLabel('Fields to change')
		.fill('{"description":"Solar wind measurements","instrument":"MAG"}');
	await submit('Save fields');
	await expect(page.getByText('Solar wind measurements', { exact: true }).first()).toBeVisible();
	await link('Overview');
	await link('Activate collection');
	await submit('Activate collection');
	await expect(page.getByText('Active', { exact: true }).first()).toBeVisible();
	await expect(page.getByRole('link', { name: 'Activate collection' })).toHaveCount(0);
});

test('publishing, previewing, assigning and pinning are distinct operations', async ({ page }) => {
	const { call, record } = await setup('registry');
	await signIn(page, 'alice', { returnTo: '/schemas?organization=registry' });
	await page.getByRole('link', { name: 'New schema' }).click();
	await expect(page.getByRole('heading', { name: 'New schema', level: 1 })).toBeVisible();
	await page.getByLabel('Schema name').fill('magnetics');
	await expect(page.getByRole('radio', { name: 'Start from scratch' })).toBeChecked();
	await page
		.getByLabel('Schema document')
		.fill('{"type":"object","properties":{"instrument":{"type":"string"}}}');
	await page.getByRole('button', { name: 'Review version', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'Resolved preview' })).toBeVisible();
	expect((await call('GET', 'organizations/registry/schemas')).items).toHaveLength(0);
	await page.getByRole('button', { name: 'Publish version' }).click();
	await expect(page).toHaveURL(/\/schemas\/[0-9a-f-]+/);
	const schema = new URL(page.url()).pathname.split('/').at(-1)!;
	await page.goto('/catalogs/registry/schema');
	await page.getByRole('link', { name: 'Assign catalog schema' }).click();
	await page.getByLabel('Schema version').selectOption(schema);
	await page.getByRole('button', { name: 'Preview impact' }).click();
	await expect(page.getByRole('heading', { name: /Impact of magnetics/ })).toBeVisible();
	expect((await call('GET', 'catalogs/registry')).schema.id).not.toBe(schema);
	await page.getByRole('button', { name: 'Assign schema' }).click();
	await expect(page).toHaveURL(/\/catalogs\/registry\/schema$/);
	expect((await call('GET', 'catalogs/registry')).schema.id).toBe(schema);
	await page.goto('/catalogs/registry/collections/fields.run042/schema');
	await page.getByRole('link', { name: 'Change schema' }).click();
	await page.getByLabel('Schema version').selectOption(schema);
	await page.getByRole('button', { name: 'Save schema' }).click();
	await expect(page).toHaveURL(/fields.run042\/schema$/);
	expect((await call('GET', 'collections/' + record.id)).schema_id).toBe(schema);
	await page.goto('/schemas/' + schema + '?organization=registry');
	await page.getByRole('link', { name: 'Used by' }).click();
	await expect(page.getByRole('heading', { name: 'Catalog assignments' })).toBeVisible();
	await expect(page.getByRole('link', { name: 'registry.fields.run042' })).toBeVisible();
	await page.getByRole('link', { name: 'Changes', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'First published version' })).toBeVisible();
	const version = await call('GET', 'schemas/' + schema);
	expect(version.extends_id).toBeNull();
	await page.getByRole('link', { name: 'New version', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'New version', level: 1 })).toBeVisible();
	const doc = page.getByLabel('Schema document');
	expect(JSON.parse(await doc.inputValue())).toEqual(version.document);
	await expect(page.getByRole('radio', { name: 'No parent' })).toBeChecked();
	await doc.fill('{"type":"object","properties":{"probe":{"type":"number"}}}');
	await page.getByRole('button', { name: 'Review version' }).click();
	await expect(page.getByRole('heading', { name: 'Changes from v1 to v2' })).toBeVisible();
	await expect(page.getByText('/properties/probe', { exact: true })).toBeVisible();
	await expect(page.getByText('Direct uses of', { exact: false })).toContainText('v1');
	await page.getByRole('button', { name: 'Publish version' }).click();
	await expect(page).toHaveURL(/\/schemas\/[0-9a-f-]+/);
	const next = await call('GET', 'schemas/' + new URL(page.url()).pathname.split('/').at(-1)!);
	expect(next.version).toBe(2);
	expect(next.extends_id).toBeNull();
	expect((await call('GET', 'catalogs/registry')).schema.id).toBe(schema);
	expect((await call('GET', 'collections/' + record.id)).schema_id).toBe(schema);
	await page.goto('/schemas?organization=registry&latest=1&name=magnetics');
	const latest = page.getByRole('table').getByRole('link', { name: 'magnetics', exact: true });
	await expect(latest).toHaveCount(1);
	await latest.click();
	await expect(page).toHaveURL('/schemas/' + next.id + '?organization=registry');
	await page.getByRole('link', { name: 'Changes', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'Changes from v1 to v2' })).toBeVisible();
	await expect(page.getByText('/properties/probe', { exact: true })).toBeVisible();
	await page.goto('/catalogs/registry/collections/fields.run042/schema');
	await page.getByRole('link', { name: 'Schema override' }).click();
	await page
		.getByLabel('Schema document')
		.fill('{"type":"object","properties":{"confidence":{"type":"number"}}}');
	await page.getByRole('button', { name: 'Save override' }).click();
	await expect(page).toHaveURL(/fields.run042\/schema$/);
	expect(
		(await call('GET', 'collections/' + record.id)).schema_override.properties.confidence.type
	).toBe('number');
});

test('access controls preserve unrelated grants and reject a stale group list', async ({
	page
}) => {
	const { call } = await setup('policies');
	const access = '/orgs/policies/access';
	await signIn(page, 'alice', { returnTo: access });
	await page.getByRole('link', { name: 'Change access' }).click();
	await page.getByLabel('Assignment type').selectOption('group');
	await page.getByRole('combobox', { name: 'Role', exact: true }).selectOption('reader');
	await page.getByLabel('Account ID or group name').fill('signals');
	await call('PUT', 'organizations/policies/grants/reader', { ldap_groups: ['scientists'] });
	await page.getByRole('button', { name: 'Apply change' }).click();
	await expect(page.getByRole('alert')).toContainText('record changed');
	expect((await call('GET', 'organizations/policies/grants')).reader).toEqual(['scientists']);
	await page.getByRole('button', { name: 'Apply change' }).click();
	await expect(page).toHaveURL(new RegExp(access + '$'));
	expect((await call('GET', 'organizations/policies/grants')).reader).toEqual([
		'scientists',
		'signals'
	]);
	const user = (await call('GET', 'auth/whoami')).user_id;
	for (const change of ['grant', 'revoke']) {
		await page.getByRole('link', { name: 'Change access' }).click();
		await page.getByRole('combobox', { name: 'Change', exact: true }).selectOption(change);
		await page.getByRole('combobox', { name: 'Role', exact: true }).selectOption('reader');
		await page.getByLabel('Account ID or group name').fill(user);
		await page.getByRole('button', { name: 'Apply change' }).click();
		await expect(page).toHaveURL(new RegExp(access + '$'));
		expect((await call('GET', 'organizations/policies/user-grants')).length).toBe(
			change === 'grant' ? 1 : 0
		);
	}
});

test('a concurrent publication requires a fresh comparison and keeps the authored edits', async ({
	page
}) => {
	const { call } = await setup('parallel');
	const path = 'organizations/parallel/schemas';
	const parent = await call('POST', path, {
		name: 'base',
		document: { type: 'object', properties: { inherited: { type: 'string' } } }
	});
	const draft = { name: 'child', extends_id: parent.id, document: { type: 'object' } };
	const child = await call('POST', path, draft);
	await signIn(page, 'alice', { returnTo: '/schemas/' + child.id + '?organization=parallel' });
	await page.getByRole('link', { name: 'New version', exact: true }).click();
	await expect(page.getByRole('radio', { name: 'Extend an existing version' })).toBeChecked();
	await expect(page.getByLabel('Parent schema')).toHaveValue(parent.id);
	const doc = page.getByLabel('Schema document');
	expect(JSON.parse(await doc.inputValue())).toEqual(draft.document);
	const edited = '{"type":"object","properties":{"local":{"type":"boolean"}}}';
	await doc.fill(edited);
	await page.getByRole('button', { name: 'Review version' }).click();
	await expect(page.getByRole('heading', { name: 'Changes from v1 to v2' })).toBeVisible();
	const other = await call('POST', path, {
		...draft,
		expected_version: 1,
		document: { type: 'object', title: 'Concurrent' }
	});
	await page.getByRole('button', { name: 'Publish version' }).click();
	await expect(page.getByRole('alert')).toContainText('latest version changed');
	await expect(doc).toHaveValue(edited);
	await expect(page.getByRole('button', { name: 'Publish version' })).toHaveCount(0);
	await page.getByRole('button', { name: 'Review version' }).click();
	await expect(page.getByRole('heading', { name: 'Changes from v2 to v3' })).toBeVisible();
	await expect(page.getByText('/title', { exact: true })).toBeVisible();
	await page.getByRole('button', { name: 'Publish version' }).click();
	await expect(page.getByRole('heading', { name: 'child v3', level: 1 })).toBeVisible();
	const versions = (await call('GET', path + '?name=child')).items;
	expect(versions.map((v: { version: number }) => v.version)).toEqual([3, 2, 1]);
	expect(versions[0].extends_id).toBe(parent.id);
	expect(versions[1]).toEqual(other);
	expect(versions[2]).toEqual(child);
});
