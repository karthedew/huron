import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { createRawSnippet, tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { page, resetAppState } from '$lib/testing/app-state.svelte';
import { catalogPageData, catalogRole } from '$lib/testing/catalog-data';
import Layout from './+layout.svelte';
vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));
vi.mock('$app/navigation', () => ({ afterNavigate: () => undefined }));
afterEach(() => {
	resetAppState();
	Reflect.deleteProperty(navigator, 'clipboard');
});
async function show(route = '/(app)/catalogs/[catalog=segment]/(overview)', role = 'reader') {
	page.route = { id: route };
	render(Layout, {
		props: {
			data: catalogPageData({ roles: [catalogRole(role)] }),
			params: { catalog: 'heliophysics' },
			children: createRawSnippet(() => ({ render: () => '<p>The tab</p>' }))
		}
	});
	await tick();
}
describe('Catalog header', () => {
	it('shows the name and copies the complete logical path', async () => {
		const writeText = vi.fn(() => Promise.resolve());
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
		await show();
		const header = screen.getByRole('banner');
		expect(
			within(header).getByRole('heading', { level: 1, name: 'Heliophysics' })
		).toBeInTheDocument();
		await within(header).getByRole('button', { name: 'Copy full path' }).click();
		expect(writeText).toHaveBeenCalledWith('heliophysics');
		expect(within(header).queryByText('Share path')).toBeNull();
		expect(screen.getByText('The tab')).toBeInTheDocument();
	});
	it.each(['reader', 'contributor'])('hides catalog settings from a %s', async (role) => {
		await show(undefined, role);
		expect(screen.queryByText('Settings')).toBeNull();
	});
	it('offers namespace creation and catalog editing in the header on any tab', async () => {
		await show('/(app)/catalogs/[catalog=segment]/(overview)/schema', 'catalog_admin');
		const header = within(screen.getByRole('banner'));
		await fireEvent.click(header.getByText('Settings'));
		expect(header.getByRole('link', { name: 'New namespace' })).toHaveAttribute(
			'href',
			'/manage/namespace?catalog=heliophysics'
		);
		expect(header.getByRole('link', { name: 'Edit catalog' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics/settings'
		);
	});
	it('links every section and marks CLI as the current page', async () => {
		await show('/(app)/catalogs/[catalog=segment]/(overview)/cli');
		const links = within(screen.getByRole('navigation', { name: 'Catalog' })).getAllByRole('link');
		expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
			['Overview', '/catalogs/heliophysics'],
			['Access', '/catalogs/heliophysics/access'],
			['Activity', '/catalogs/heliophysics/activity'],
			['Schema', '/catalogs/heliophysics/schema'],
			['Assets', '/catalogs/heliophysics/assets'],
			['CLI', '/catalogs/heliophysics/cli']
		]);
		expect(links.filter((link) => link.getAttribute('aria-current') === 'page')).toEqual([
			links.at(-1)
		]);
	});
});
