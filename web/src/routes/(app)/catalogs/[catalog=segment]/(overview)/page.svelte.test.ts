import { render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Namespace, RoleGrant } from '$api/types';
import { namespaceFixture } from '$lib/testing/api-fixtures';
import { page, resetAppState } from '$lib/testing/app-state.svelte';
import { catalogPageData, catalogRole } from '$lib/testing/catalog-data';
import Page from './+page.svelte';

vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));

afterEach(() => {
	resetAppState();
});

const ROOT = [
	namespaceFixture({
		id: 'n1',
		name: 'fields',
		path: 'fields',
		collections_allowed: true,
		namespace_count: 0,
		collection_count: 60
	}),
	namespaceFixture({ id: 'n2', name: 'solar-wind', path: 'solar-wind', namespace_count: 2 })
];

async function show(
	namespaces: Namespace[],
	{
		roles = [],
		storage = false,
		nextCursor = null,
		path = '/catalogs/heliophysics'
	}: { roles?: RoleGrant[]; storage?: boolean; nextCursor?: string | null; path?: string } = {}
) {
	page.url = new URL(`http://localhost:4173${path}`);
	const data = catalogPageData({ roles });
	render(Page, {
		props: {
			data: {
				...data,
				catalog: { ...data.catalog, storage },
				namespaces,
				nextCursor,
				namespaceSort: { sort: 'name', order: 'asc' }
			},
			params: { catalog: 'heliophysics' },
			form: undefined
		}
	});
	await tick();
}

describe('the catalog overview', () => {
	it('lists the top-level namespaces with separate child counts', async () => {
		await show(ROOT);
		const [fields, solarWind] = within(screen.getByRole('table', { name: 'Top-level namespaces' }))
			.getAllByRole('row')
			.slice(1);
		expect(within(fields).getByRole('link', { name: 'fields' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics/namespaces/fields'
		);
		expect(
			within(fields)
				.getAllByRole('cell')
				.slice(0, 2)
				.map((cell) => cell.textContent)
		).toEqual(['0', '60']);
		expect(
			within(solarWind)
				.getAllByRole('cell')
				.slice(0, 2)
				.map((cell) => cell.textContent)
		).toEqual(['2', '0']);
		expect(document.title).toBe('Heliophysics · Heliophysics Division · Datalake');
		expect(screen.queryByRole('region', { name: /Create/ })).toBeNull();
	});

	it('shows contributors no hint', async () => {
		await show(ROOT, { roles: [catalogRole('contributor')], storage: true });
		expect(screen.queryByRole('region', { name: /Create/ })).toBeNull();
		expect(screen.queryByRole('link', { name: 'Storage' })).toBeNull();
	});

	it('keeps storage on Overview and leaves catalog edits in the header menu', async () => {
		await show(ROOT, { roles: [catalogRole('catalog_admin')], storage: true });
		expect(screen.getByRole('link', { name: 'Storage' })).toHaveAttribute(
			'href',
			'/storage/' + catalogPageData().catalog.id
		);
		expect(screen.queryByRole('link', { name: 'New namespace' })).toBeNull();
		expect(screen.queryByRole('link', { name: 'Edit catalog' })).toBeNull();
	});

	it('says when the catalog has no namespaces', async () => {
		await show([], { roles: [catalogRole('catalog_admin')] });
		expect(screen.getByText('No namespaces yet.')).toBeInTheDocument();
		expect(screen.queryByRole('region', { name: 'Create a namespace here' })).toBeNull();
	});

	it('pages through the namespaces and says when a later page is empty', async () => {
		await show(ROOT, { nextCursor: 'n3' });
		expect(
			within(screen.getByRole('navigation', { name: 'Namespace pages' })).getByRole('link', {
				name: 'Next page'
			})
		).toHaveAttribute('href', '/catalogs/heliophysics?cursor=n3');
		document.body.innerHTML = '';
		await show([], { path: '/catalogs/heliophysics?cursor=n9' });
		expect(screen.getByText('No namespaces on this page.')).toBeInTheDocument();
		expect(screen.getByRole('link', { name: 'First page' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics'
		);
	});

	it('says when the page link it came from expired', async () => {
		await show(ROOT, { path: '/catalogs/heliophysics?notice=page_expired' });
		expect(screen.getByRole('note')).toHaveTextContent(
			'That page link expired; showing the first page.'
		);
	});
});
