import { render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it } from 'vitest';
import type { RoleGrant } from '$api/types';
import { organizationFixture } from '$lib/testing/api-fixtures';
import { catalogPageData, catalogRole } from '$lib/testing/catalog-data';
import Page from './+page.svelte';
async function show(role: RoleGrant, authorizationMode?: string) {
	render(Page, {
		props: {
			data: { ...catalogPageData({ roles: [role] }), authorizationMode },
			params: { catalog: 'heliophysics' }
		}
	});
	await tick();
}
describe('catalog CLI', () => {
	it('gives readers search without administrative commands', async () => {
		await show(catalogRole('reader'));
		expect(
			within(screen.getByRole('region', { name: 'Search this catalog' })).getByRole('textbox')
		).toHaveValue('datalake --catalog heliophysics search');
		expect(screen.queryByRole('region', { name: 'Create a namespace here' })).toBeNull();
		expect(screen.queryByRole('region', { name: 'Grant a catalog role' })).toBeNull();
	});
	it('gives administrators namespace creation and grants for users and groups', async () => {
		await show(catalogRole('catalog_admin'));
		expect(
			within(screen.getByRole('region', { name: 'Create a namespace here' })).getByRole('textbox')
		).toHaveValue(
			'datalake --catalog heliophysics create namespace heliophysics.<name> --allow-collections'
		);
		expect(
			within(screen.getByRole('region', { name: 'Grant a catalog role' })).getByRole('textbox')
		).toHaveValue('datalake --catalog heliophysics adm grant <role> <ldap-group>');
		expect(
			within(screen.getByRole('region', { name: 'Grant a user access to this catalog' })).getByRole(
				'textbox'
			)
		).toHaveValue('datalake --catalog heliophysics adm grant <role> --user <user-id>');
	});
	it.each(['internal', 'oidc_groups', 'unknown'])(
		'keeps namespace creation without grant commands for a catalog admin in %s',
		async (mode) => {
			await show(catalogRole('catalog_admin'), mode);
			expect(screen.getByRole('region', { name: 'Create a namespace here' })).toBeInTheDocument();
			expect(screen.queryByRole('region', { name: /Grant/ })).toBeNull();
		}
	);
	it.each([
		['internal', 'Grant a user access to this catalog'],
		['oidc_groups', 'Grant a catalog role']
	])('gives an organization admin only the active grant command in %s', async (mode, name) => {
		await show(
			{ scope: 'organization', scope_id: organizationFixture().id, role: 'org_admin' },
			mode
		);
		expect(screen.getByRole('region', { name: /Grant/ })).toHaveAccessibleName(name);
	});
});
