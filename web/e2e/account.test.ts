import { expect } from '@playwright/test';
import { USERS } from './support/fixture.mjs';
import { ApiSession, signIn, stack, test } from './support/harness.ts';

/** `YYYY-MM-DD HH:mm UTC`, as the web formats timestamps. */
const TIMESTAMP = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$/;

test.describe('the account page', () => {
	test('changes appearance from settings and keeps the toolbar in sync', async ({ page }) => {
		await signIn(page, 'dave', { returnTo: '/account' });
		await page
			.getByRole('navigation', { name: 'Account settings' })
			.getByText('Appearance')
			.click();
		await page.getByRole('button', { name: 'Dark', exact: true }).click();
		await expect(page.getByRole('button', { name: 'Use light mode' })).toBeVisible();
		await page.reload();
		await expect(page.getByRole('button', { name: 'Dark', exact: true })).toHaveAttribute(
			'aria-pressed',
			'true'
		);
		await page.getByRole('button', { name: 'Use light mode' }).click();
		await expect(page.getByRole('button', { name: 'Light', exact: true })).toHaveAttribute(
			'aria-pressed',
			'true'
		);
	});

	test("shows a contributor's identity, groups and roles", async ({ page }) => {
		await signIn(page, 'dave');
		await page.goto('/account');
		await expect(page).toHaveTitle('Account · Datalake');
		const main = page.getByRole('main');

		const you = main.getByRole('region', { name: 'Signed in' });
		const profile = await (await ApiSession.as('dave')).get('auth/whoami');
		expect(profile.body).toHaveProperty('user_id');
		const id = (profile.body as { user_id: string }).user_id;
		await expect(you.getByRole('definition').filter({ hasText: id })).toHaveText(id);
		await expect(you.getByRole('button', { name: 'Copy account ID' })).toBeVisible();
		await expect(main.getByRole('region', { name: 'Service features' })).toContainText(
			'Accounts and groups'
		);
		await expect(you.getByText(USERS.dave.name, { exact: true })).toBeVisible();
		await expect(you.getByText('dave', { exact: true })).toBeVisible();
		await expect(you.locator('time')).toHaveText(TIMESTAMP);

		const groups = main.getByRole('region', { name: 'Groups', exact: true });
		await expect(groups.locator('time')).toHaveText(TIMESTAMP);
		await expect(groups.getByRole('listitem')).toHaveText([...USERS.dave.groups].sort());
		await expect(groups).toContainText(
			'Groups are read when you sign in; if you were just added to a group, sign out and sign in again.'
		);

		const roles = main.getByRole('region', { name: 'Roles', exact: true });
		// Organizations come before catalogs: helio and geo grant dave's groups organization-wide.
		await expect(roles.getByRole('listitem').locator('p').first()).toHaveText(
			'You are a reader of every catalog of Earth Science.'
		);
		await expect(roles.getByRole('listitem')).toHaveCount(5);
		await expect(roles).toContainText(
			'You are a contributor to every catalog of Heliophysics Division.'
		);
		await expect(roles).toContainText('You are a reader of Geoscience in Earth Science.');
		await expect(roles).toContainText(
			'You are a contributor to Heliophysics in Heliophysics Division.'
		);
		await expect(roles).toContainText(
			'You are a contributor to Space Weather in Heliophysics Division.'
		);
		const geoscience = roles.getByRole('link', { name: 'Geoscience' });
		await expect(geoscience).toHaveAttribute('href', '/catalogs/geoscience');
		// Within a sentence, color alone would not set the link apart.
		await expect(geoscience).toHaveCSS('text-decoration-line', 'underline');

		const cli = main.getByRole('region', { name: 'Log in, then show your name, groups and roles' });
		await expect(cli.locator('code')).toHaveText('datalake login\ndatalake whoami');
		expect(await main.textContent()).not.toContain(stack.apiUrl);
	});

	test('names the platform role without organization creation or platform access controls', async ({
		page
	}) => {
		await signIn(page, 'alice');
		await page.goto('/account');
		const main = page.getByRole('main');
		const roles = main.getByRole('region', { name: 'Roles', exact: true });
		await expect(roles.getByRole('listitem')).toHaveCount(1);
		await expect(roles).toContainText('You are a platform administrator.');
		await expect(roles).toContainText('You can create organizations');
		await expect(main.getByRole('link', { name: 'New organization' })).toHaveCount(0);
		await expect(main.getByRole('link', { name: 'Platform access' })).toHaveCount(0);
	});

	test("links an organization administrator's organization", async ({ page }) => {
		await signIn(page, 'bob');
		await page.goto('/account');
		const roles = page.getByRole('main').getByRole('region', { name: 'Roles', exact: true });
		await expect(roles).toContainText(
			'You are an organization administrator of Heliophysics Division.'
		);
		await roles.getByRole('link', { name: 'Heliophysics Division' }).click();
		await expect(page).toHaveURL('/orgs/helio');
	});

	test('explains an account without groups or roles, and signs out', async ({ page }) => {
		await signIn(page, 'mallory');
		await page.goto('/account');
		const main = page.getByRole('main');
		await expect(main.getByText('Datalake received no groups for your account.')).toBeVisible();
		await expect(main.getByText('You have no roles in Datalake.')).toBeVisible();
		await main.getByRole('button', { name: 'Sign out', exact: true }).click();
		await expect(page).toHaveURL('/login?status=signed-out');
	});
});
