import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { createRawSnippet, tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { page, resetAppState } from '$lib/testing/app-state.svelte';
import { catalogPageData, catalogRole, collectionOf } from '$lib/testing/catalog-data';
import Layout from './+layout.svelte';
vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));
vi.mock('$app/navigation', () => ({ afterNavigate: () => undefined }));
afterEach(() => {
	resetAppState();
	Reflect.deleteProperty(navigator, 'clipboard');
});
const OVERVIEW = '/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]';
const TARGET = 'catalog=heliophysics&identifier=solar-wind.ace.mag-l2-2024';

async function show(route = OVERVIEW, role = 'reader', collection = collectionOf()) {
	page.route = { id: route };
	render(Layout, {
		props: {
			data: { ...catalogPageData({ roles: [catalogRole(role)] }), collection, trail: [] },
			params: { catalog: 'heliophysics', identifier: 'solar-wind.ace.mag-l2-2024' },
			children: createRawSnippet(() => ({ render: () => '<p>The tab</p>' }))
		}
	});
	await tick();
}
describe('Collection header', () => {
	it('shows the name and copies the complete logical path', async () => {
		const writeText = vi.fn(() => Promise.resolve());
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
		await show();
		const header = screen.getByRole('banner');
		expect(
			within(header).getByRole('heading', { level: 1, name: 'ACE magnetometer level 2, 2024' })
		).toBeInTheDocument();
		await within(header).getByRole('button', { name: 'Copy full path' }).click();
		expect(writeText).toHaveBeenCalledWith('heliophysics.solar-wind.ace.mag-l2-2024');
		expect(within(header).queryByText('Share path')).toBeNull();
		expect(screen.getByText('The tab')).toBeInTheDocument();
	});
	it('hides collection settings from readers', async () => {
		await show();
		expect(screen.queryByText('Settings')).toBeNull();
	});
	it('offers both metadata editors for a contributor on another tab', async () => {
		await show(OVERVIEW + '/activity', 'contributor');
		const header = within(screen.getByRole('banner'));
		await fireEvent.click(header.getByText('Settings'));
		expect(header.getByRole('link', { name: 'Edit metadata' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/metadata/edit'
		);
		expect(header.getByRole('link', { name: 'Update fields' })).toHaveAttribute(
			'href',
			'/manage/metadata?' + TARGET
		);
		expect(header.queryByRole('link', { name: 'Activate collection' })).toBeNull();
	});
	it.each([undefined, 'ready'])(
		'offers activation for a draft with %s storage',
		async (storage) => {
			await show(OVERVIEW, 'contributor', collectionOf({ state: 'draft', storage }));
			await fireEvent.click(screen.getByText('Settings'));
			expect(screen.getByRole('link', { name: 'Activate collection' })).toHaveAttribute(
				'href',
				'/manage/activate?' + TARGET
			);
		}
	);
	it('keeps metadata editable while a draft waits for storage', async () => {
		await show(OVERVIEW, 'catalog_admin', collectionOf({ state: 'draft', storage: 'pending' }));
		await fireEvent.click(screen.getByText('Settings'));
		expect(screen.getByRole('link', { name: 'Edit metadata' })).toBeVisible();
		expect(screen.queryByRole('link', { name: 'Activate collection' })).toBeNull();
	});
	it('links every section and marks CLI as the current page', async () => {
		await show('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/cli');
		const links = within(screen.getByRole('navigation', { name: 'Collection' })).getAllByRole(
			'link'
		);
		expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
			['Overview', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024'],
			['Metadata', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/metadata'],

			['Activity', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/activity'],
			['Schema', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/schema'],
			['Assets', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/assets'],
			['CLI', '/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/cli']
		]);
		expect(links.filter((link) => link.getAttribute('aria-current') === 'page')).toEqual([
			links.at(-1)
		]);
	});
});
