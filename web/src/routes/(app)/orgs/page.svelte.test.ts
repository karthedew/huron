import { render, screen, within } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Organization } from '$api/types';
import { organizationFixture } from '$lib/testing/api-fixtures';
import { fakeUser } from '$lib/testing/events';
import Page from './+page.svelte';

const state = vi.hoisted(() => ({ page: { url: new URL('http://localhost:4173/orgs') } }));
vi.mock('$app/state', () => state);

afterEach(() => {
	state.page.url = new URL('http://localhost:4173/orgs');
});

const HELIO = organizationFixture();
const GEO = organizationFixture({
	id: 'o-geo',
	name: 'geo',
	display_name: 'Earth Science',
	description: '',
	catalog_count: 1
});

function show(
	organizationList: Organization[],
	{
		nextCursor = null,
		path = '/orgs',
		groups = ['helio-readers'],
		admin = false,
		managed = false
	}: {
		nextCursor?: string | null;
		path?: string;
		groups?: string[];
		admin?: boolean;
		managed?: boolean;
	} = {}
) {
	state.page.url = new URL(`http://localhost:4173${path}`);
	return render(Page, {
		props: {
			data: {
				user: fakeUser({ groups }),
				organizations: organizationList,
				organizationsUnavailable: false,
				roles: admin ? [{ role: 'platform_admin', scope: 'platform', scope_id: null }] : [],
				rolesUnavailable: false,
				managed,
				rememberedOrganization: null,
				organization: null,
				organizationList,
				nextCursor
			},
			params: {},
			form: undefined
		}
	});
}

describe('/orgs page', () => {
	it('offers platform administrators the creation form alongside the organizations', () => {
		show([GEO], { admin: true });
		expect(screen.getByRole('link', { name: 'New organization' })).toHaveAttribute(
			'href',
			expect.stringMatching(/^\/manage\/organization\??$/)
		);
		expect(screen.queryByRole('link', { name: 'Platform access' })).not.toBeInTheDocument();
	});

	it('offers a single creation link in first-organization setup', () => {
		show([], { admin: true });
		expect(screen.getByText('Set up your first organization')).toBeVisible();
		expect(screen.getAllByRole('link', { name: 'New organization' })).toHaveLength(1);
	});

	it('keeps creation on an empty later page without restarting setup', () => {
		show([], { admin: true, path: '/orgs?cursor=c9' });
		expect(screen.getByRole('link', { name: 'New organization' })).toBeVisible();
		expect(screen.queryByText('Set up your first organization')).not.toBeInTheDocument();
	});

	it('hides creation when the operator manages organizations', () => {
		show([GEO], { admin: true, managed: true });
		expect(screen.queryByRole('link', { name: 'New organization' })).not.toBeInTheDocument();
	});

	it('shows a card per organization', () => {
		show([GEO, HELIO]);
		expect(screen.queryByRole('link', { name: 'New organization' })).not.toBeInTheDocument();
		expect(
			screen.getByRole('heading', { level: 1, name: 'All organizations' })
		).toBeInTheDocument();
		const [geo, helio] = screen.getAllByRole('link');
		expect(geo).toHaveAttribute('href', '/orgs/geo');
		expect(within(geo).getByText('Earth Science')).toBeInTheDocument();
		expect(within(geo).getByText('geo')).toBeInTheDocument();
		expect(within(geo).getByText('1 catalog')).toBeInTheDocument();
		expect(within(helio).getByText('Sun and solar wind.')).toBeInTheDocument();
		expect(within(helio).getByText('2 catalogs')).toBeInTheDocument();
		expect(document.title).toBe('All organizations · Datalake');
	});

	it('names an organization without a display name once', () => {
		show([organizationFixture({ display_name: '' })]);
		const card = screen.getByRole('link');
		expect(within(card).getAllByText('helio')).toHaveLength(1);
	});

	it('pages through the organizations', () => {
		show([GEO], { nextCursor: 'c2' });
		const pages = screen.getByRole('navigation', { name: 'Organization pages' });
		expect(within(pages).getByRole('link', { name: 'Next page' })).toHaveAttribute(
			'href',
			'/orgs?cursor=c2'
		);
	});

	it('explains an empty first page with the groups and a sign-out button', () => {
		show([], { groups: ['helio-readers', 'lab-members'] });
		expect(screen.getByText("You don't have access to any organization yet.")).toBeInTheDocument();
		expect(screen.getByText('helio-readers')).toBeInTheDocument();
		expect(screen.getByText('lab-members')).toBeInTheDocument();
		expect(
			screen.getByText(/Groups are read when you sign in; if you were just added to a group/)
		).toBeInTheDocument();
		const form = screen.getByRole('button', { name: 'Sign out' }).closest('form');
		expect(form).toHaveAttribute('action', '/logout');
		expect(form).toHaveAttribute('method', 'POST');
	});

	it('says on an empty first page when Datalake received no groups', () => {
		show([], { groups: [] });
		expect(screen.getByText('Datalake received no groups for your account.')).toBeInTheDocument();
	});

	it('says an empty later page holds no organizations', () => {
		show([], { path: '/orgs?cursor=c9' });
		expect(screen.getByText('No organizations on this page.')).toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument();
	});

	it('says when an expired page link brought the user back to the first page', () => {
		show([HELIO], { path: '/orgs?notice=page_expired' });
		expect(screen.getByRole('note')).toHaveTextContent(
			'That page link expired; showing the first page.'
		);
	});
});
