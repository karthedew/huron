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
});
