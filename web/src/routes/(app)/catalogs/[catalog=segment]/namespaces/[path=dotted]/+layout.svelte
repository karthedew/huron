<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import ResourceToolbar from '$design/components/ResourceToolbar.svelte';
	import type { ToolbarAction } from '$lib/toolbar';
	import { catalogCapabilities } from '$lib/capabilities';
	import SectionNav from '$design/components/SectionNav.svelte';
	import type { LayoutProps } from './$types';
	let { data, children }: LayoutProps = $props();
	const namespace = $derived(data.namespace);
	const params = $derived({ catalog: data.catalog.name, path: namespace.path });
	const actions = $derived.by((): ToolbarAction[] => {
		const can = catalogCapabilities(data.roles, data.catalog, data.organizations);
		const items: ToolbarAction[] = [];
		if (can.contribute && namespace.collections_allowed)
			items.push({ task: 'collection', ...params });
		if (can.administerCatalog)
			items.push({ task: 'namespace', ...params }, { task: 'policy', ...params });
		return items;
	});
	const sections = $derived([
		{
			label: 'Overview',
			href: resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]'
		},
		{
			label: 'Assets',
			href: resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets'
		},
		{
			label: 'CLI',
			href: resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/cli', params),
			current: page.route.id === '/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/cli'
		}
	]);
</script>

<header class="border-b border-app-line">
	<ResourceToolbar title={namespace.name} identifier={namespace.identifier} {actions} />
	<SectionNav label="Namespace" {sections} />
</header>
<div class="mt-6">{@render children()}</div>
