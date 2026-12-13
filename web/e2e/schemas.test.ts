import { expect } from '@playwright/test';
import { SCHEMAS } from './support/fixture.mjs';
import {
	ApiSession,
	organizationSwitcher,
	horizontalOverflow,
	signIn,
	test
} from './support/harness.ts';

const ORGANIZATION_SCHEMA = SCHEMAS[0];

test('browses organization versions, their resolved fields and their platform parent', async ({
	page
}) => {
	await signIn(page, 'erin');
	await page.goto(`/schemas?organization=${ORGANIZATION_SCHEMA.organization}`);
	await expect(page.getByRole('heading', { name: 'Schemas', level: 1 })).toBeVisible();
	const versions = page.getByRole('table', { name: 'Published schema versions' });
	await versions.getByRole('link', { name: ORGANIZATION_SCHEMA.name, exact: true }).click();
	await expect(
		page.getByRole('heading', { name: `${ORGANIZATION_SCHEMA.name} v1`, level: 1 })
	).toBeVisible();
	const fields = page.getByRole('table', { name: 'Resolved schema fields' });
	await expect(fields.getByRole('rowheader', { name: /Mission/ })).toBeVisible();
	await expect(fields.getByRole('rowheader', { name: /Title/ })).toBeVisible();
	await page.getByText('Authored schema', { exact: true }).click();
	const authored = page.getByRole('table', { name: 'Authored schema fields' });
	await expect(authored.getByRole('rowheader', { name: /Mission/ })).toBeVisible();
	await expect(authored.getByRole('rowheader', { name: /Title/ })).toHaveCount(0);
	await page.getByRole('link', { name: `${ORGANIZATION_SCHEMA.extends} v1`, exact: true }).click();
	await expect(
		page.getByRole('heading', { name: `${ORGANIZATION_SCHEMA.extends} v1`, level: 1 })
	).toBeVisible();
	await page.getByRole('link', { name: 'Back to schemas' }).click();
	await expect(page).toHaveURL('/schemas?organization=');
	await expect(page.getByRole('heading', { name: 'Shared bases' })).toBeVisible();
});

test('changes schema source from the toolbar and explains an empty organization registry', async ({
	page
}) => {
	await signIn(page, 'alice');
	await page.goto('/schemas?organization=helio');
	const switcher = organizationSwitcher(page);
	await switcher.summary.click();
	await switcher.panel.getByRole('link', { name: /Earth Science/ }).click();
	await expect(page).toHaveURL('/schemas?organization=geo');
	await expect(page.getByText('No schema versions have been published here.')).toBeVisible();
	await expect(page.getByRole('link', { name: 'New schema' })).toHaveAttribute(
		'href',
		'/manage/schema?org=geo'
	);
	const source = page.getByRole('navigation', { name: 'Schema source' });
	const local = source.getByRole('link', { name: /Earth Science Organization schemas/ });
	const shared = source.getByRole('link', { name: /Shared bases All organizations/ });
	await expect(local).toHaveAttribute('aria-current', 'true');
	await shared.click();
	await expect(shared).toHaveAttribute('aria-current', 'true');
	await expect(local).toHaveAttribute('href', '/schemas?organization=geo');
	await expect(page.getByRole('link', { name: 'New schema' })).toHaveCount(0);
	await expect(page.getByRole('table', { name: 'Published schema versions' })).toBeVisible();
});

test('conceals hidden organization schemas and keeps platform schemas readable', async ({
	page
}) => {
	const api = await ApiSession.as('erin');
	const answer = await api.get(`organizations/${ORGANIZATION_SCHEMA.organization}/schemas`);
	const body = answer.body;
	if (typeof body !== 'object' || body === null || !('items' in body) || !Array.isArray(body.items))
		throw new Error('fixture schema page is missing');
	const entry: unknown = body.items[0];
	if (
		typeof entry !== 'object' ||
		entry === null ||
		!('id' in entry) ||
		typeof entry.id !== 'string'
	)
		throw new Error('fixture schema entry is missing');
	await signIn(page, 'mallory');
	for (const path of ['/schemas?organization=helio', `/schemas/${entry.id}`]) {
		await page.goto(path);
		await expect(
			page.getByRole('heading', { name: "Not found, or you don't have access.", level: 1 })
		).toBeVisible();
	}
	await page.goto('/schemas?organization=');
	await expect(page.getByRole('link', { name: 'huron-base', exact: true })).toBeVisible();
});

for (const width of [390, 816, 1440]) {
	test(`schema pages keep their tables inside the page at ${width}`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await signIn(page, 'erin');
		await page.goto('/schemas?organization=helio');
		expect(await horizontalOverflow(page)).toBe(0);
		await page.getByRole('link', { name: ORGANIZATION_SCHEMA.name, exact: true }).click();
		await expect(
			page.getByRole('heading', { name: `${ORGANIZATION_SCHEMA.name} v1`, level: 1 })
		).toBeVisible();
		expect(await horizontalOverflow(page)).toBe(0);
	});
}

test('filters versions and opens a schema from the explorer on a phone', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await signIn(page, 'erin', { returnTo: '/schemas?organization=helio' });
	const explorer = page.getByRole('complementary', { name: 'Schema explorer' });
	await explorer.getByRole('button', { name: 'Explorer' }).click();
	await expect(explorer.getByRole('link', { name: 'New schema' })).toHaveCount(0);
	await explorer.getByRole('searchbox').fill('missing');
	await expect(explorer.getByText('No matches on this page.')).toBeVisible();
	await explorer.getByRole('searchbox').fill(ORGANIZATION_SCHEMA.name.slice(0, 4));
	const version = explorer.getByRole('link', {
		name: 'Open ' + ORGANIZATION_SCHEMA.name + ' version 1'
	});
	await version.click();
	await expect(page.getByRole('heading', { level: 1 })).toHaveText(
		ORGANIZATION_SCHEMA.name + ' v1'
	);
	await explorer.getByRole('button', { name: 'Explorer' }).click();
	await expect(version).toHaveAttribute('aria-current', 'page');
});

test('switches the shared version usage list when an organization is selected', async ({
	page
}) => {
	await signIn(page, 'alice', { returnTo: '/schemas?organization=' });
	await page.getByRole('table').getByRole('link', { name: 'huron-base', exact: true }).click();
	await expect(page).toHaveURL(/\/schemas\/[0-9a-f-]+$/);
	const version = new URL(page.url()).pathname;
	await page.getByRole('link', { name: 'Used by', exact: true }).click();
	const main = page.getByRole('main');
	const org = main.getByRole('combobox', { name: 'Organization', exact: true });
	await expect(main.getByRole('button', { name: 'Show usage' })).toHaveCount(0);
	for (const [scope, catalog] of [
		['geo', 'geoscience'],
		['helio', 'heliophysics']
	]) {
		await org.selectOption(scope);
		await expect(page).toHaveURL(version + '?view=uses&scope=' + scope);
		await expect(main.getByRole('link', { name: catalog, exact: true })).toBeVisible();
		await expect(org).toHaveValue(scope);
	}
});
