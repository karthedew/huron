import { render, screen } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import type { HierarchyPage } from '$lib/server/hierarchy';
import Hierarchy from './Hierarchy.svelte';

vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));

function show(enabled: boolean, path?: string) {
	const data: HierarchyPage = {
		catalogName: 'sky',
		path,
		view: 'namespace',
		enabled,
		linked: true,
		permissions: {
			linked: true,
			can_manage: false,
			can_link: false,
			can_provision: false,
			provision_enabled: false,
			native_enabled: enabled
		},
		rows: null,
		detail: null,
		requests: null,
		selected: null,
		descriptions: null,
		binding: null,
		parent: null,
		unavailable: false,
		changed: false,
		link: null,
		create: null,
		revise: null,
		describe: null
	};
	render(Hierarchy, { props: { data, form: null } });
}

it('directs readers to the local namespace list for Icechunk and Iceberg', () => {
	show(true);
	expect(screen.getByRole('link', { name: 'catalog overview' })).toHaveAttribute(
		'href',
		'/catalogs/sky'
	);
	expect(document.body).toHaveTextContent('Under Assets, choose Icechunk or Iceberg.');
});

it('omits the Polaris directions on deployments without Polaris', () => {
	show(false);
	expect(screen.queryByRole('link', { name: 'catalog overview' })).toBeNull();
	expect(screen.getByText('Live metadata is disabled for this deployment.')).toBeVisible();
});

it('offers direct repository navigation in the namespace', () => {
	show(true, 'wind');
	expect(screen.queryByRole('link', { name: 'catalog overview' })).toBeNull();
	expect(screen.getByRole('link', { name: 'Icechunk' })).toHaveAttribute(
		'href',
		'/catalogs/sky/namespaces/wind/assets?view=icechunk'
	);
});
