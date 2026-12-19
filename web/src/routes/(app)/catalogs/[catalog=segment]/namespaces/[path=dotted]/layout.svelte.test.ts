import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { createRawSnippet, tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { page, resetAppState } from '$lib/testing/app-state.svelte';
import { catalogPageData, catalogRole } from '$lib/testing/catalog-data';
import { namespaceFixture } from '$lib/testing/api-fixtures';
import Layout from './+layout.svelte';
vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));
vi.mock('$app/navigation', () => ({ afterNavigate: () => undefined }));
afterEach(() => {
	resetAppState();
	Reflect.deleteProperty(navigator, 'clipboard');
});
async function show(
	route = '/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]',
	role = 'reader',
	collections = false
) {
	page.route = { id: route };
	render(Layout, {
		props: {
			data: {
				...catalogPageData({ roles: [catalogRole(role)] }),
				namespace: namespaceFixture({ collections_allowed: collections }),
				trail: []
			},
			params: { catalog: 'heliophysics', path: 'solar-wind' },
			children: createRawSnippet(() => ({ render: () => '<p>The tab</p>' }))
		}
	});
	await tick();
}
describe('Namespace header', () => {
	it('shows the name and copies the complete logical path', async () => {
		const writeText = vi.fn(() => Promise.resolve());
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
		await show();
		const header = screen.getByRole('banner');
		expect(
			within(header).getByRole('heading', { level: 1, name: 'solar-wind' })
		).toBeInTheDocument();
		await within(header).getByRole('button', { name: 'Copy full path' }).click();
		expect(writeText).toHaveBeenCalledWith('heliophysics.solar-wind');
		expect(within(header).queryByText('Share path')).toBeNull();
		expect(screen.getByText('The tab')).toBeInTheDocument();
	});
	it('offers child creation and policy for a structural namespace', async () => {
		await show(undefined, 'catalog_admin');
		await fireEvent.click(screen.getByText('Settings'));
		expect(screen.getByRole('link', { name: 'New namespace' })).toHaveAttribute(
			'href',
			'/manage/namespace?catalog=heliophysics&path=solar-wind'
		);
		expect(screen.getByRole('link', { name: 'Namespace settings' })).toHaveAttribute(
			'href',
			'/manage/policy?catalog=heliophysics&path=solar-wind'
		);
		expect(screen.queryByRole('link', { name: 'New collection' })).toBeNull();
	});
	it('only offers contributors a new collection when the namespace allows it', async () => {
		await show(undefined, 'contributor', true);
		await fireEvent.click(screen.getByText('Settings'));
		expect(screen.getByRole('link', { name: 'New collection' })).toHaveAttribute(
			'href',
			'/manage/collection?catalog=heliophysics&path=solar-wind'
		);
		expect(screen.queryByRole('link', { name: 'New namespace' })).toBeNull();
		expect(screen.queryByRole('link', { name: 'Namespace settings' })).toBeNull();
	});
	it.each(['reader', 'contributor'])(
		'hides the empty menu for a %s in a structural namespace',
		async (role) => {
			await show(undefined, role);
			expect(screen.queryByText('Settings')).toBeNull();
		}
	);
	it('links every section and marks CLI as the current page', async () => {
		await show('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/cli');
		const links = within(screen.getByRole('navigation', { name: 'Namespace' })).getAllByRole(
			'link'
		);
		expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
			['Overview', '/catalogs/heliophysics/namespaces/solar-wind'],
			['Assets', '/catalogs/heliophysics/namespaces/solar-wind/assets'],
			['CLI', '/catalogs/heliophysics/namespaces/solar-wind/cli']
		]);
		expect(links.filter((link) => link.getAttribute('aria-current') === 'page')).toEqual([
			links.at(-1)
		]);
	});
});
