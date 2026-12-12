<script lang="ts">
	import ManageLink from '$design/components/ManageLink.svelte';
	import { capabilities } from '$lib/capabilities';
	import { resolve } from '$app/paths';

	import { page } from '$app/state';
	import CatalogList from '$design/components/CatalogList.svelte';
	import EmptyState from '$design/components/EmptyState.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import { displayName } from '$lib/names';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data }: PageProps = $props();
	const organization = $derived(data.organizationDetails);
	const firstPage = $derived(!page.url.searchParams.get('cursor'));
</script>

<svelte:head><title>{pageTitle('Catalogs', displayName(organization))}</title></svelte:head>
<PageExpiredNotice />
{#if page.url.searchParams.get('saved') === '1'}<p role="status">Changes saved</p>{/if}
{#if capabilities(data.roles, { organizationId: organization.id }).administerOrganization}
	<div class="mb-4 flex flex-wrap gap-2">
		<ManageLink task="catalog" org={organization.name} />
		{#if data.rawProfiles?.length}<a
				class="action"
				href={resolve('/(app)/storage/[id=uuid]', { id: organization.id }) +
					'?org=' +
					organization.name}>Storage</a
			>{/if}
		{#if !organization.declared}<a
				class="action"
				href={resolve('/(app)/orgs/[org=segment]/settings', { org: organization.name })}
				>Edit organization</a
			>{/if}
	</div>
{/if}
{#if organization.description}<p class="mt-0 mb-4 max-w-3xl wrap-anywhere">
		{organization.description}
	</p>{/if}
{#if organization.declared}<p class="mb-6 text-xs text-app-muted">
		Declared in the service configuration.
	</p>{/if}
{#if data.catalogs.length > 0}<CatalogList catalogs={data.catalogs} sort={data.catalogSort} />
{:else if firstPage}<EmptyState title="No catalogs you can see in this organization.">
		{#if capabilities(data.roles, { organizationId: organization.id }).administerOrganization}
			<p class="mx-auto mt-3 mb-0 max-w-lg text-sm">
				{#if data.rawProfiles?.length}
					For NFS files, open <strong>Storage</strong> before you create a catalog. Wait for the
					directory to be ready. For metadata alone, choose <strong>New catalog</strong>.
				{:else}
					Choose <strong>New catalog</strong> to group related data under a shared schema.
				{/if}
			</p>
		{/if}
	</EmptyState>
{:else}<p class="text-app-muted">No catalogs on this page.</p>{/if}
<Pager label="Catalog pages" next={data.nextCursor} />
