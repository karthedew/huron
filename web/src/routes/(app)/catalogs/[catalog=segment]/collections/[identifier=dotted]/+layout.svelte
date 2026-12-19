<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import ResourceToolbar from '$design/components/ResourceToolbar.svelte';
	import SectionNav from '$design/components/SectionNav.svelte';
	import { catalogCapabilities } from '$lib/capabilities';
	import { identifierInCatalog } from '$lib/explorer';
	import type { ToolbarAction } from '$lib/toolbar';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const collection = $derived(data.collection);
	const params = $derived({
		catalog: collection.catalog,
		identifier: identifierInCatalog(collection.identifier)
	});
	const actions = $derived.by(() => {
		if (!catalogCapabilities(data.roles, data.catalog, data.organizations).contribute) return [];
		const items: ToolbarAction[] = [
			{
				edit: 'saveMetadata',
				href: resolve(
					'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata/edit',
					params
				)
			},
			{ task: 'metadata', ...params }
		];
		if (collection.state === 'draft' && (!collection.storage || collection.storage === 'ready')) {
			items.push({ task: 'activate', ...params });
		}
		return items;
	});
	const sections = $derived([
		{
			label: 'Overview',
			href: resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]'
		},
		{
			label: 'Metadata',
			href: resolve(
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata',
				params
			),
			current:
				page.route.id?.startsWith(
					'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata'
				) ?? false
		},
		{
			label: 'Activity',
			href: resolve(
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/activity',
				params
			),
			current:
				page.route.id ===
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/activity'
		},
		{
			label: 'Schema',
			href: resolve(
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/schema',
				params
			),
			current:
				page.route.id === '/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/schema'
		},
		{
			label: 'Assets',
			href: resolve(
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/assets',
				params
			),
			current:
				page.route.id === '/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/assets'
		},
		{
			label: 'CLI',
			href: resolve(
				'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/cli',
				params
			),
			current:
				page.route.id === '/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/cli'
		}
	]);
</script>

<header class="border-b border-app-line">
	<ResourceToolbar
		title={collection.title ?? collection.identifier}
		identifier={collection.identifier}
		{actions}
	/>
	<SectionNav label="Collection" {sections} />
</header>

<div class="pt-5">{@render children()}</div>
