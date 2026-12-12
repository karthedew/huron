<script lang="ts">
	import ManageLink from '$design/components/ManageLink.svelte';

	import { Pencil, CircleCheck } from '@lucide/svelte';
	import { catalogCapabilities } from '$lib/capabilities';

	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import EmptyState from '$design/components/EmptyState.svelte';
	import NamespaceList from '$design/components/NamespaceList.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import { countLabel } from '$lib/format';
	import { displayName } from '$lib/names';
	import { visibleOrganization } from '$lib/organizations';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data }: PageProps = $props();
	const catalog = $derived(data.catalog);
	const owner = $derived(visibleOrganization(catalog.organization, data.organizations));
	const firstPage = $derived(!page.url.searchParams.get('cursor'));
	const title = $derived(
		pageTitle(displayName(catalog), owner ? displayName(owner) : catalog.organization)
	);
</script>

<svelte:head><title>{title}</title></svelte:head>
<PageExpiredNotice />
{#if page.url.searchParams.get('saved') === '1'}
	<p
		role="status"
		class="mb-4 flex items-center gap-2 rounded-md border border-app-note-line bg-app-note p-3 text-sm"
	>
		<CircleCheck size={16} />Changes saved
	</p>
{/if}
<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
	{#if catalog.description}<p class="m-0 min-w-0 grow basis-60 wrap-anywhere">
			{catalog.description}
		</p>{/if}
	{#if catalogCapabilities(data.roles, data.catalog, data.organizations).administerCatalog}
		<div class="flex flex-wrap gap-2">
			<ManageLink task="namespace" catalog={catalog.name} />
			{#if catalog.storage}<a
					class="action"
					href={resolve('/(app)/storage/[id=uuid]', { id: catalog.id })}>Storage</a
				>{/if}
			<a
				class="action"
				href={resolve('/(app)/catalogs/[catalog=segment]/(overview)/settings', {
					catalog: catalog.name
				})}><Pencil size={14} />Edit catalog</a
			>
		</div>
	{/if}
</div>

<dl class="mt-0 mb-6 flex flex-wrap gap-x-6 gap-y-3 text-sm">
	<div>
		<dt class="text-xs text-app-muted">Organization</dt>
		<dd class="m-0">
			<a href={resolve('/(app)/orgs/[org=segment]', { org: catalog.organization })}
				>{owner ? displayName(owner) : catalog.organization}</a
			>
		</dd>
	</div>
	<div>
		<dt class="text-xs text-app-muted">Schema</dt>
		<dd class="m-0">
			<a
				href={resolve('/(app)/catalogs/[catalog=segment]/(overview)/schema', {
					catalog: catalog.name
				})}>{catalog.schema.name} v{catalog.schema.version}</a
			>
		</dd>
	</div>
	<div>
		<dt class="text-xs text-app-muted">Contents</dt>
		<dd class="m-0">{countLabel(catalog.namespace_count, 'namespace')} in total</dd>
	</div>
</dl>
<section aria-labelledby="catalog-namespaces">
	<h2 id="catalog-namespaces" class="m-0 mb-3 border-0 p-0 text-base font-semibold">Namespaces</h2>
	{#if data.namespaces.length > 0}
		<NamespaceList
			label="Top-level namespaces"
			namespaces={data.namespaces}
			sort={data.namespaceSort}
		/>
	{:else if firstPage}
		<EmptyState title="No namespaces yet.">
			{#if catalogCapabilities(data.roles, data.catalog, data.organizations).administerCatalog}
				<p class="mx-auto mt-3 mb-0 max-w-lg text-sm">
					Create a namespace to group related collections. Select <strong>Allow collections</strong> to
					add drafts there.
				</p>
			{/if}
		</EmptyState>
	{:else}<p class="m-0 text-app-muted">No namespaces on this page.</p>{/if}
	<Pager label="Namespace pages" next={data.nextCursor} />
</section>
