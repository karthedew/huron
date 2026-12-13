import { render, screen } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import { fakeUser } from '$lib/testing/events';
import Page from './+page.svelte';

describe('Admin settings', () => {
	it('hides the access form link for an unsupported assignment mode', () => {
		render(Page, {
			props: {
				data: {
					user: fakeUser(),
					organizations: [],
					organizationsUnavailable: false,
					roles: [{ role: 'platform_admin', scope: 'platform', scope_id: null }],
					rolesUnavailable: false,
					rememberedOrganization: null,
					organization: null,
					authorizationMode: 'unknown'
				},
				params: {},
				form: undefined
			}
		});
		expect(screen.queryByRole('link', { name: 'Platform access' })).toBeNull();
		expect(screen.getByText('Platform access is unavailable.')).toBeVisible();
	});

	it.each([
		['internal', 'a Huron account'],
		['oidc_groups', 'a group'],
		['directory', 'a Huron account or group'],
		[undefined, 'a Huron account or group']
	])('offers platform access for %s assignments', (authorizationMode, recipient) => {
		render(Page, {
			props: {
				data: {
					user: fakeUser(),
					organizations: [],
					organizationsUnavailable: false,
					roles: [{ role: 'platform_admin', scope: 'platform', scope_id: null }],
					rolesUnavailable: false,
					rememberedOrganization: null,
					organization: null,
					authorizationMode
				},
				params: {},
				form: undefined
			}
		});
		expect(screen.getByRole('heading', { name: 'Admin settings', level: 1 })).toBeVisible();
		expect(screen.getByText(/Grant or revoke/)).toHaveTextContent(`for ${recipient}.`);
		const link = screen.getByRole('link', { name: 'Platform access' }) as HTMLAnchorElement;
		expect(link.pathname).toBe('/manage/access');
		expect(link.search).toBe('');
	});
});
