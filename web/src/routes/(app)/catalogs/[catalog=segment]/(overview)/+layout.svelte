<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import ResourceToolbar from '$design/components/ResourceToolbar.svelte';
	import SectionNav from '$design/components/SectionNav.svelte';
	import { catalogCapabilities } from '$lib/capabilities';
	import { displayName } from '$lib/names';
	import type { ToolbarAction } from '$lib/toolbar';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const catalog = $derived(data.catalog);
	const params = $derived({ catalog: catalog.name });
	const actions: ToolbarAction[] = $derived(
		catalogCapabilities(data.roles, catalog, data.organizations).administerCatalog
			? [
					{ task: 'namespace', ...params },
					{
						edit: 'saveCatalog',
						href: resolve('/(app)/catalogs/[catalog=segment]/(overview)/settings', params)
					}
				]
			: []
	);
	const schemaHref = $derived(
		resolve('/(app)/catalogs/[catalog=segment]/(overview)/schema', params)
	);
	const sections = $derived([
		{
			label: 'Overview',
			href: resolve('/(app)/catalogs/[catalog=segment]/(overview)', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)'
		},
		{
			label: 'Access',
			href: resolve('/(app)/catalogs/[catalog=segment]/(overview)/access', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)/access'
		},
		{
			label: 'Activity',
			href: resolve('/(app)/catalogs/[catalog=segment]/(overview)/activity', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)/activity'
		},
		{
			label: 'Schema',
			href: schemaHref,
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)/schema'
		},
		{
			label: 'Assets',
			href: resolve('/(app)/catalogs/[catalog=segment]/(overview)/assets', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)/assets'
		},
		{
			label: 'CLI',
			href: resolve('/(app)/catalogs/[catalog=segment]/(overview)/cli', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/(overview)/cli'
		}
	]);
</script>

<header class="border-b border-app-line">
	<ResourceToolbar title={displayName(catalog)} identifier={catalog.name} {actions} />
	<SectionNav label="Catalog" {sections} />
</header>

<div class="mt-6">{@render children()}</div>
