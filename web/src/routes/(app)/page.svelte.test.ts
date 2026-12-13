import { render, screen, within } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import type { Organization } from '$api/types';
import { organizationFixture } from '$lib/testing/api-fixtures';
import { fakeUser } from '$lib/testing/events';
import Page from './+page.svelte';

function show(
	organizationList: Organization[],
	groups: string[] = ['helio-readers'],
	mode = 'directory',
	admin = false,
	managed = false
) {
	return render(Page, {
		props: {
			data: {
				user: fakeUser({ groups }),
				organizations: organizationList,
				organizationsUnavailable: false,
				authorizationMode: mode,
				managed,
				roles: admin ? [{ role: 'platform_admin', scope: 'platform', scope_id: null }] : [],
				rolesUnavailable: false,
				rememberedOrganization: null,
				organization: null,
				organizationList
			},
			params: {},
			form: undefined
		}
	});
}

describe('/ page', () => {
	it('lists organizations with their names, descriptions and catalog counts', () => {
		show([
			organizationFixture(),
			organizationFixture({
				id: 'o2',
				name: 'geo',
				display_name: '',
				description: '',
				catalog_count: 1
			})
		]);
		expect(screen.getByRole('heading', { level: 1, name: 'Organizations' })).toBeInTheDocument();
		const links = screen.getAllByRole('link');
		expect(links.map((link) => link.getAttribute('href'))).toEqual(['/orgs/helio', '/orgs/geo']);
		expect(within(links[0]).getByText('Heliophysics Division')).toBeInTheDocument();
		expect(within(links[0]).getByText('helio')).toBeInTheDocument();
		expect(within(links[0]).getByText('2 catalogs')).toBeInTheDocument();
		expect(within(links[1]).getByText('geo')).toBeInTheDocument();
		expect(within(links[1]).getByText('1 catalog')).toBeInTheDocument();
	});

	it('offers organization creation to a platform admin on the chooser', () => {
		show(
			[organizationFixture(), organizationFixture({ id: 'o2', name: 'geo' })],
			[],
			'internal',
			true
		);
		expect(screen.getByRole('link', { name: 'New organization' })).toBeVisible();
		expect(screen.queryByRole('link', { name: 'Platform access' })).not.toBeInTheDocument();
	});

	it('explains the empty state with the groups and a sign-out button', () => {
		show([], ['helio-readers', 'lab-members']);
		expect(screen.getAllByRole('heading')).toHaveLength(1);
		expect(screen.getByRole('heading', { level: 1, name: 'Organizations' })).toBeInTheDocument();
		expect(screen.getByText("You don't have access to any organization yet.")).toBeInTheDocument();
		expect(screen.getByText('helio-readers')).toBeInTheDocument();
		expect(screen.getByText('lab-members')).toBeInTheDocument();
		expect(
			screen.getByText(/Groups are read when you sign in; if you were just added to a group/)
		).toBeInTheDocument();
		const button = screen.getByRole('button', { name: 'Sign out' });
		expect(button.closest('form')).toHaveAttribute('action', '/logout');
		expect(button.closest('form')).toHaveAttribute('method', 'POST');
	});

	it('guides the first platform admin without asking them to request access', () => {
		show([], [], 'internal', true);
		expect(screen.getAllByRole('link', { name: 'New organization' })).toHaveLength(1);
		expect(screen.getByText('Set up your first organization')).toBeVisible();
		expect(screen.queryByText(/no groups/)).toBeNull();
	});
	it('explains operator-managed organizations without offering creation', () => {
		show([], [], 'internal', true, true);
		expect(screen.queryByRole('link', { name: 'New organization' })).toBeNull();
		expect(screen.getByText(/operator manages organizations/)).toBeVisible();
	});
	it('points to the profile for a direct role', () => {
		show([], [], 'internal');
		expect(screen.getByRole('link', { name: 'Find your account ID' })).toHaveAttribute(
			'href',
			'/account'
		);
		expect(screen.queryByText(/Groups are read/)).toBeNull();
	});
	it('explains group access without offering an inactive direct grant', () => {
		show([], [], 'oidc_groups');
		expect(screen.getByText(/which company group/)).toBeVisible();
		expect(screen.queryByText(/request a direct role/)).toBeNull();
	});

	it('says when Datalake received no groups', () => {
		show([], []);
		expect(screen.getByText('Datalake received no groups for your account.')).toBeInTheDocument();
	});
});
