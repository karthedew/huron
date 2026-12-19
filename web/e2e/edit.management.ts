import { expect } from '@playwright/test';
import {
	ApiSession,
	openSettings,
	openSettingsDialog,
	settingsToggle,
	signIn,
	stack,
	test
} from './support/harness.ts';
import { USERS } from './support/fixture.mjs';
import { huronToken } from './support/seed.mjs';

async function administrator() {
	const token = await huronToken({ apiUrl: stack.apiUrl, issuer: stack.issuer }, 'alice');
	return async function call(method: string, path: string, body?: unknown, version?: string) {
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
		return res.status === 204 ? null : res.json();
	};
}

async function setup(name: string) {
	const call = await administrator();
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
	const dialog = await openSettingsDialog(page, 'Edit metadata');
	const title = dialog.getByRole('textbox', { name: 'Title' });
	await title.fill('Solar wind');
	await call(
		'PATCH',
		'collections/' + record.id,
		{ metadata: { description: 'Fresh description' } },
		'"1"'
	);
	const save = dialog.getByRole('button', { name: 'Save changes' });
	await save.click();
	await expect(dialog.getByRole('alert')).toContainText('Someone saved');
	await expect(page).toHaveURL(path);
	await expect(title).toHaveValue('Solar wind');
	await expect(dialog.getByRole('textbox', { name: 'Description' })).toHaveValue(
		'Fresh description'
	);
	const reviewed = dialog.getByRole('checkbox', { name: 'I reviewed the current values' });
	await reviewed.check();
	await call(
		'PATCH',
		'collections/' + record.id,
		{ metadata: { description: 'Updated again' } },
		'"2"'
	);
	await save.click();
	await expect(dialog.getByRole('textbox', { name: 'Description' })).toHaveValue('Updated again');
	await expect(reviewed).not.toBeChecked();
	await expect(title).toHaveValue('Solar wind');
	await reviewed.check();
	await save.click();
	await expect(dialog).toBeHidden();
	await expect(page.getByText('Changes saved', { exact: true })).toBeVisible();
	const current = await call('GET', 'collections/' + record.id);
	expect(current.metadata).toEqual({
		title: 'Solar wind',
		description: 'Updated again',
		instrument: 'SWEAP'
	});
	expect(current.state).toBe('draft');
	expect(current.version).toBe(4);
});

test.describe('progressive enhancement', () => {
	test.use({ javaScriptEnabled: false });
	test('Settings links open full pages and support cancellation and save without JavaScript', async ({
		page
	}) => {
		const { call } = await setup('manual');
		await signIn(page, 'alice', { returnTo: '/catalogs/manual' });
		const settings = settingsToggle(page);
		await settings.click();
		await page.getByRole('link', { name: 'Edit catalog' }).click();
		await expect(page).toHaveURL('/catalogs/manual/settings');
		await page.getByLabel('Display name').fill('Abandoned');
		await page.getByRole('link', { name: 'Cancel' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar observations');
		await settings.click();
		await page.getByRole('link', { name: 'Edit catalog' }).click();
		await page.getByLabel('Display name').fill('Parker Solar Probe');
		await page.getByRole('button', { name: 'Save changes' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Parker Solar Probe');
		expect((await call('GET', 'catalogs/manual')).name).toBe('manual');
		const metadata = '/catalogs/manual/collections/fields.run042/metadata';
		for (const [path, name, editor] of [
			['/orgs/manual', 'Edit organization', '/orgs/manual/settings'],
			[
				'/catalogs/manual/namespaces/fields',
				'Namespace settings',
				'/manage/policy?catalog=manual&path=fields'
			],
			[metadata, 'Edit metadata', metadata + '/edit']
		]) {
			await page.goto(path);
			await settings.click();
			await page.getByRole('link', { name, exact: true }).click();
			await expect(page).toHaveURL(editor);
			await page.getByRole('link', { name: 'Cancel', exact: true }).click();
			await expect(page).toHaveURL(path);
		}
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
	await signIn(page, 'alice', { returnTo: '/orgs' });
	const link = (name: string) => page.getByRole('link', { name, exact: true });
	const dialog = page.getByRole('dialog');
	const save = async (name: string) => {
		await dialog.getByRole('button', { name, exact: true }).click();
		await expect(dialog).toBeHidden();
	};

	await link('New organization').click();
	await expect(link('Cancel')).toHaveAttribute('href', '/orgs');
	await page.getByLabel('Identifier').fill('voyager');
	await page.getByRole('button', { name: 'Create organization' }).click();
	await expect(page).toHaveURL('/orgs/voyager');
	await expect(link('Settings')).toHaveCount(0);
	await openSettingsDialog(page, 'Edit organization');
	await dialog.getByLabel('Display name').fill('Voyager science');
	await save('Save changes');
	await expect(page).toHaveURL('/orgs/voyager?saved=1');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Voyager science');

	await openSettingsDialog(page, 'New catalog');
	await dialog.getByLabel('Identifier').fill('physics');
	await save('Create catalog');
	await expect(page).toHaveURL('/catalogs/physics');
	await openSettingsDialog(page, 'Edit catalog');
	await dialog.getByLabel('Display name').fill('Abandoned');
	await page.keyboard.press('Escape');
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL('/catalogs/physics');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('physics');

	await openSettingsDialog(page, 'New namespace');
	const input = dialog.getByLabel('Identifier');
	await input.fill('Invalid name');
	await dialog.getByRole('button', { name: 'Create namespace' }).click();
	await expect(dialog.getByRole('alert')).toContainText('lowercase');
	await expect(input).toHaveValue('Invalid name');
	await input.fill('fields');
	await save('Create namespace');
	const namespace = '/catalogs/physics/namespaces/fields';
	await expect(page).toHaveURL(namespace);
	await expect(link('Settings')).toHaveCount(0);
	await expect(link('Namespace settings')).toBeHidden();
	await expect(link('New namespace')).toBeHidden();
	await openSettings(page);
	await expect(link('New collection')).toHaveCount(0);
	await expect(link('New namespace')).toHaveAttribute(
		'href',
		/manage\/namespace\?catalog=physics&path=fields$/
	);
	await link('New namespace').click();
	await dialog.getByLabel('Identifier').fill('abandoned');
	await dialog.getByRole('button', { name: 'Cancel', exact: true }).click();
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL(namespace);
	await expect(link('abandoned')).toHaveCount(0);

	await openSettingsDialog(page, 'Namespace settings');
	await dialog.getByLabel('Allow collections').check();
	await save('Save changes');
	await expect(page).toHaveURL(namespace);
	await openSettingsDialog(page, 'New collection');
	await dialog.getByLabel('Identifier').fill('mag');
	await dialog.getByRole('textbox', { name: 'Title', exact: true }).fill('Solar readings');
	await save('Create draft');
	const collection = '/catalogs/physics/collections/fields.mag';
	await expect(page).toHaveURL(collection + '/metadata');
	await openSettingsDialog(page, 'Update fields');
	await dialog
		.getByLabel('Fields to change')
		.fill('{"description":"Solar wind measurements","instrument":"MAG"}');
	await save('Save fields');
	await expect(page.getByText('Solar wind measurements', { exact: true }).first()).toBeVisible();
	await link('Overview').click();
	await expect(page).toHaveURL(collection);
	await openSettingsDialog(page, 'Activate collection');
	await save('Activate collection');
	await expect(page.getByText('Active', { exact: true }).first()).toBeVisible();
	await openSettings(page);
	await expect(link('Edit metadata')).toBeVisible();
	await expect(link('Activate collection')).toHaveCount(0);
});

test('schema validation preserves the draft and only a successful review enables publication', async ({
	page
}) => {
	const { call } = await setup('validation');
	const registry = 'organizations/validation/schemas';
	await signIn(page, 'alice', { returnTo: '/manage/schema?org=validation' });
	const main = page.getByRole('main');
	const name = main.getByLabel('Schema name');
	const document = main.getByLabel('Schema document');
	const validate = main.getByRole('button', { name: 'Validate schema', exact: true });
	const review = main.getByRole('button', { name: 'Review version', exact: true });
	const publish = main.getByRole('button', { name: 'Publish version', exact: true });
	const alert = main.getByRole('alert');
	await name.fill('flags');
	await main.getByRole('radio', { name: 'Start from scratch' }).check();

	const nested = '{"type":"object","properties":{"flag":{"type":"boolean","required":true}}}';
	await document.fill(nested);
	await validate.click();
	await expect(alert).toContainText('/properties/flag/required');
	await expect(alert).toContainText(/array of unique field names/i);
	await expect(document).toHaveValue(nested);
	await expect(publish).toHaveCount(0);

	const valid = JSON.stringify(
		{ type: 'object', properties: { required: { type: 'boolean' } }, required: ['required'] },
		null,
		2
	);
	await document.fill(valid);
	await validate.click();
	await expect(main.getByRole('status')).toContainText('Schema is valid.');
	await expect(alert).toHaveCount(0);
	await expect(name).toHaveValue('flags');
	await expect(document).toHaveValue(valid);
	await expect(publish).toHaveCount(0);
	expect((await call('GET', registry)).items).toHaveLength(0);

	const invalid = '{"type":"object","required":true}';
	await document.fill(invalid);
	await review.click();
	await expect(alert).toContainText('/required');
	await expect(document).toHaveValue(invalid);
	await expect(publish).toHaveCount(0);

	await document.fill(valid);
	await review.click();
	await expect(publish).toBeVisible();
	expect((await call('GET', registry)).items).toHaveLength(0);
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

test('a role change updates navigation and a revoked administrator cannot save an open form', async ({
	page,
	context
}) => {
	const call = await administrator();
	const user = await ApiSession.as('mallory');
	const { body } = await user.get('auth/whoami');
	if (!body || typeof body !== 'object' || !('user_id' in body) || typeof body.user_id !== 'string')
		throw new Error('Missing account ID');
	const assignment = 'platform/user-grants/platform_admin/' + body.user_id;
	const admin = page.getByRole('link', { name: 'Admin settings' });
	await signIn(page, 'mallory', { returnTo: '/account' });
	await expect(page.getByRole('heading', { level: 1, name: 'Account' })).toBeVisible();
	await expect(admin).toHaveCount(0);
	const openForm = await context.newPage();
	await call('PUT', assignment);
	try {
		await page.getByRole('link', { name: 'Schemas', exact: true }).click();
		await expect(admin).toBeVisible();
		await admin.click();
		await expect(page.getByRole('link', { name: 'Platform access' })).toBeVisible();
		await openForm.goto('/manage/access');
		await openForm.getByLabel('Assignment type').selectOption('group');
		await openForm.getByLabel('Account ID or group name').fill('revoked-test-group');
	} finally {
		await call('DELETE', assignment);
	}
	await page.getByRole('link', { name: 'Account', exact: true }).click();
	await expect(page).toHaveURL('/account');
	await expect(admin).toHaveCount(0);
	const response = openForm.waitForResponse((r) => r.request().method() === 'POST');
	await openForm.getByRole('button', { name: 'Apply change' }).click();
	expect((await response).status()).toBe(403);
	await expect(openForm.getByRole('heading', { level: 1 })).toHaveText(
		"You don't have permission to see this."
	);
	expect((await call('GET', 'platform/grants')).ldap_groups).not.toContain('revoked-test-group');
	expect((await user.get('platform/grants')).status).toBe(403);
});

test('a catalog-only administrator can manage that catalog without access to organization grants', async ({
	page
}) => {
	const { call } = await setup('scoped');
	await call('PUT', 'organizations/scoped/grants/org_admin', { ldap_groups: USERS.bob.groups });
	await call('PUT', 'catalogs/scoped/grants/catalog_admin', { ldap_groups: USERS.carol.groups });
	await signIn(page, 'carol', { returnTo: '/orgs/scoped' });
	const tabs = page.getByRole('navigation', { name: 'Organization', exact: true });
	await expect(tabs).toBeVisible();
	await expect(tabs.getByRole('link', { name: 'Access' })).toHaveCount(0);
	await expect(settingsToggle(page)).toHaveCount(0);
	expect((await page.request.get('/orgs/scoped/access')).status()).toBe(403);
	expect((await page.request.get('/manage/access?org=scoped')).status()).toBe(403);
	await page.goto('/catalogs/scoped/access');
	await expect(settingsToggle(page)).toBeVisible();
	await expect(page.getByText('Inherited from scoped', { exact: true }).first()).toBeVisible();
	await expect(
		page
			.getByRole('link', { name: 'scoped', exact: true })
			.and(page.locator('a[href$="/orgs/scoped/access"]'))
	).toHaveCount(0);
	await page.getByRole('link', { name: 'Change access' }).click();
	await expect(
		page.getByRole('combobox', { name: 'Role', exact: true }).getByRole('option')
	).toHaveText(['Contributor', 'Reader']);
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

test.describe('asset management without scripts', () => {
	test.use({ javaScriptEnabled: false });
	test('a linked namespace accepts a registration and cancels it before dispatch', async ({
		page
	}) => {
		const { call } = await setup('links');
		const root = '/catalogs/links';
		await signIn(page, 'alice', { returnTo: root + '/assets' });
		const link = (name: string) => page.getByRole('link', { name, exact: true });
		const button = (name: string) => page.getByRole('button', { name, exact: true });
		const foreign: string[] = [];
		page.on('request', (request) => {
			if (new URL(request.url()).origin !== stack.webOrigin || request.headers().authorization)
				foreign.push(request.method());
		});
		await expect(page.getByText('Unbound', { exact: true })).toBeVisible();
		await link('Link').focus();
		await page.keyboard.press('Enter');
		await page.getByLabel('Deployment').fill('pilot');
		await page.getByLabel('Realm').fill('science');
		await page.getByLabel('Native catalog name').fill('links');
		await page.getByLabel('Registration identity').fill('009007199254740993');
		await button('Save link').click();
		await expect(page.getByText('009007199254740993')).toBeVisible();
		const assets = root + '/namespaces/fields/assets';
		await page.goto(assets + '?view=link');
		await page.getByLabel('Native namespace name').fill('fields.v1');
		await page.getByLabel('Registration identity').fill('42');
		await button('Save link').click();
		await expect(page.getByText('fields.v1', { exact: true })).toBeVisible();
		await link('Requests').click();
		await page.getByLabel('Registration type').selectOption('icechunk');
		await page.getByLabel('Native name').fill('wind');
		await button('Submit request').click();
		await expect(page.getByText('pending', { exact: true })).toBeVisible();
		await button('Cancel request').click();
		await expect(page.getByText('cancelled', { exact: true })).toBeVisible();
		expect((await call('GET', 'catalogs/links/namespaces/fields/provision')).items[0].state).toBe(
			'cancelled'
		);
		expect(foreign).toEqual([]);
	});
	test('a field mapping captures the original collection revision and preserves deep links', async ({
		page
	}) => {
		const { call, record } = await setup('descriptions');
		await call('POST', 'collections/' + record.id + '/activate', undefined, '"1"');
		const path = '/catalogs/descriptions/collections/fields.run042/assets';
		await signIn(page, 'alice', { returnTo: path });
		await page.getByRole('link', { name: 'View field mappings' }).click();
		const fields = page.getByLabel('Fields and concept IDs');
		await fields.fill('{"title":"observation:title"}');
		await page.getByRole('button', { name: 'Publish mapping' }).click();
		await expect(page.getByRole('status').filter({ hasText: 'Mapping published.' })).toBeVisible();
		await page.goto(path);
		await page.getByLabel('Field mapping').selectOption({ index: 1 });
		await page.getByLabel('Processing level').fill('Raw');
		await page.getByRole('button', { name: 'Capture description' }).click();
		await expect(page.getByRole('heading', { name: record.id })).toBeVisible();
		const detail = page.url();
		await page.getByRole('link', { name: 'descriptions.fields · Descriptions' }).click();
		await page.getByRole('link', { name: /Fields.*Raw/ }).click();
		expect(new URL(page.url()).pathname).toEqual(new URL(detail).pathname);
	});
});
test('a catalog admin cannot edit a stale link form after revocation or see a sibling organization', async ({
	page
}) => {
	const { call } = await setup('granted');
	await setup('concealed');
	const grants = 'catalogs/granted/grants/';
	await call('PUT', grants + 'catalog_admin', { ldap_groups: USERS.carol.groups });
	await call('PUT', grants + 'reader', { ldap_groups: USERS.carol.groups });
	const path = '/catalogs/granted/assets';
	await signIn(page, 'carol', { returnTo: path + '?view=link' });
	await page.getByLabel('Deployment').fill('pilot');
	await page.getByLabel('Realm').fill('science');
	await page.getByLabel('Native catalog name').fill('granted');
	await page.getByLabel('Registration identity').fill('12');
	await call('PUT', grants + 'catalog_admin', { ldap_groups: [] });
	await page.getByRole('button', { name: 'Save link' }).click();
	expect((await call('GET', 'catalogs/granted/binding')).target).toBeNull();
	await page.goto(path);
	await expect(page.getByText('Browse', { exact: true })).toBeVisible();
	await expect(page.getByRole('link', { name: 'Link', exact: true })).toHaveCount(0);
	expect((await page.request.get('/catalogs/concealed/assets')).status()).toBe(404);
});

test('search, quick matches and relationships drop a revoked catalog together', async ({
	page
}) => {
	const call = await administrator();
	await call('POST', 'organizations', { name: 'inventory' });
	async function describe(catalog: string, title: string) {
		const cat = await call('POST', 'organizations/inventory/catalogs', { name: catalog });
		const scope = 'catalogs/' + catalog;
		await call('PUT', scope + '/grants/reader', { ldap_groups: USERS.carol.groups });
		await call('POST', scope + '/namespaces', { name: 'data', collections_allowed: true });
		const record = await call('POST', scope + '/namespaces/data/collections', {
			name: 'run',
			metadata: { title, description: 'Solar wind', labels: { mission: 'probe' } }
		});
		const active = await call('POST', 'collections/' + record.id + '/activate', undefined, '"1"');
		const series = 'schemas/' + cat.schema.id + '/mappings';
		const versions = await call('GET', series);
		const mapping =
			versions.items[0] ?? (await call('POST', series, { fields: { title: 'observation:title' } }));
		return await call('POST', 'collections/' + record.id + '/assets', {
			expected_version: active.version,
			mapping_id: mapping.id,
			level: 'Raw'
		});
	}
	const visible = await describe('inventory-public', 'Wind records');
	const hidden = await describe('inventory-review', 'Wind calibration');
	await call('POST', 'relationships', {
		source_id: visible.id,
		target_id: hidden.id,
		relation: 'related',
		evidence: 'Calibration table applied'
	});
	const results = page.getByRole('region', { name: 'Results', exact: true });
	const suggestions = page.getByRole('search', { name: 'Site search' });
	const field = suggestions.getByRole('searchbox');
	const search = '/search?organization=inventory&type=all&q=wind&label=mission%3Dprobe';
	await signIn(page, 'carol', { returnTo: search });
	await results.getByRole('link', { name: 'Assets 2' }).click();
	await expect(page.getByLabel('Object type')).toHaveValue('asset');
	await expect(results.getByRole('link', { name: 'Wind calibration' })).toHaveAttribute(
		'href',
		'/assets/' + hidden.id
	);
	await field.fill('calibration');
	await expect(suggestions.getByRole('link', { name: /Collection asset/ })).toHaveAttribute(
		'href',
		'/assets/' + hidden.id
	);
	await field.press('Escape');
	await results.getByRole('link', { name: 'Wind records' }).click();
	await expect(page).toHaveURL('/assets/' + visible.id);
	await expect(page.getByText('Calibration table applied', { exact: true })).toBeVisible();
	await call('PUT', 'catalogs/inventory-review/grants/reader', { ldap_groups: [] });
	await page.reload();
	await expect(page.getByText('No visible relationships.')).toBeVisible();
	await page.goto(search);
	await expect(results.getByRole('link', { name: 'Assets 1' })).toBeVisible();
	await expect(results.getByText('Wind calibration')).toHaveCount(0);
	await field.fill('calibration');
	await expect(suggestions.getByText('No quick matches')).toBeVisible();
	expect((await page.request.get('/assets/' + hidden.id)).status()).toBe(404);
});
