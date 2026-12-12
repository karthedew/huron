import { expect } from '@playwright/test';
import { signIn, stack, test } from './support/harness.ts';
import { huronToken, seed } from './support/seed.mjs';

test('a bound draft has a ready file directory before activation', async ({ page }) => {
	test.skip(process.env.HURON_E2E_RAW !== '1', 'Uses isolated temporary storage');
	await seed({ apiUrl: stack.apiUrl, issuer: stack.issuer });
	const token = await huronToken({ apiUrl: stack.apiUrl, issuer: stack.issuer }, 'alice');
	async function call(method: string, path: string, body?: unknown) {
		const response = await fetch(stack.apiUrl + '/api/v1/' + path, {
			method,
			headers: { authorization: 'Bearer ' + token, 'content-type': 'application/json' },
			body: JSON.stringify(body)
		});
		expect(response.ok, path + ' ' + response.status).toBeTruthy();
		return response.json();
	}
	const org = await call('POST', 'organizations', { name: 'surface' });
	if (process.env.HURON_VISUAL_DIR) {
		await call('POST', 'organizations', { name: 'water' });
		await call('POST', 'organizations', { name: 'basecamp' });
		await call('POST', 'organizations/basecamp/catalogs', { name: 'emptycat' });
	}
	await signIn(page, 'alice', { returnTo: '/orgs/surface' });
	await page.getByRole('link', { name: 'Storage', exact: true }).click();
	await page.getByLabel('Storage profile').selectOption('demo');
	await page.getByRole('button', { name: 'Bind profile' }).click();
	await expect(page.getByText(/^(pending|ready)$/i)).toBeVisible();
	await expect.poll(async () => (await call('GET', 'operations/' + org.id)).state).toBe('ready');
	const cat = await call('POST', 'organizations/surface/catalogs', { name: 'surface' });
	await expect.poll(async () => (await call('GET', 'operations/' + cat.id)).state).toBe('ready');
	const ns = await call('POST', 'catalogs/surface/namespaces', {
		name: 'fields',
		collections_allowed: true
	});
	await expect.poll(async () => (await call('GET', 'operations/' + ns.id)).state).toBe('ready');
	const record = await call('POST', 'catalogs/surface/namespaces/fields/collections', {
		name: 'run',
		metadata: { title: 'Surface temperature' }
	});
	await expect.poll(async () => (await call('GET', 'operations/' + record.id)).state).toBe('ready');
	await page.goto('/catalogs/surface/collections/fields.run');
	await page.getByRole('link', { name: 'Files', exact: true }).click();
	await expect(page.getByRole('heading', { name: 'Contributor access' })).toBeVisible();
	await expect(page.getByText('Unavailable', { exact: true })).toBeVisible();
	const received = page.waitForEvent('download');
	await page.getByRole('link', { name: /observations.csv/ }).click();
	const file = await received;
	expect(file.suggestedFilename()).toBe('observations.csv');
	expect(await file.failure()).toBeNull();
	await page.getByRole('link', { name: 'measurements' }).click();
	await expect(page.getByText('This folder is empty.')).toBeVisible();
});
