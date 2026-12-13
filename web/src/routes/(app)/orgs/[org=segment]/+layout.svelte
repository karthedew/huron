<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import ResourceToolbar from '$design/components/ResourceToolbar.svelte';
	import type { ToolbarAction } from '$lib/toolbar';
	import { canReadOrganizationGrants, capabilities } from '$lib/capabilities';
	import SectionNav from '$design/components/SectionNav.svelte';
	import { displayName } from '$lib/names';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const organization = $derived(data.organizationDetails);
	const actions = $derived.by((): ToolbarAction[] => {
		if (!capabilities(data.roles, { organizationId: organization.id }).administerOrganization)
			return [];
		const org = organization.name;
		const items: ToolbarAction[] = [{ task: 'catalog', org }];
		if (!organization.declared)
			items.push({
				edit: 'saveOrganization',
				href: resolve('/(app)/orgs/[org=segment]/settings', { org })
			});
		return items;
	});
	const sections = $derived([
		{
			label: 'Catalogs',
			href: resolve('/(app)/orgs/[org=segment]', { org: organization.name }),
			current: page.route.id === '/(app)/orgs/[org=segment]',
			count: organization.catalog_count
		},
		...(canReadOrganizationGrants(data.roles, organization.id)
			? [
					{
						label: 'Access',
						href: resolve('/(app)/orgs/[org=segment]/access', { org: organization.name }),
						current: page.route.id === '/(app)/orgs/[org=segment]/access'
					}
				]
			: []),
		{
			label: 'CLI',
			href: resolve('/(app)/orgs/[org=segment]/cli', { org: organization.name }),
			current: page.route.id === '/(app)/orgs/[org=segment]/cli'
		}
	]);
</script>

<header class="border-b border-app-line">
	<ResourceToolbar title={displayName(organization)} identifier={organization.name} {actions} />
	<SectionNav label="Organization" {sections} />
</header>

<div class="mt-6">{@render children()}</div>
