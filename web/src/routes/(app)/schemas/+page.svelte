<script lang="ts">
	import SchemaWorkspace from '$design/components/SchemaWorkspace.svelte';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { Braces } from '@lucide/svelte';
	import Badge from '$design/components/Badge.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import ScrollRegion from '$design/components/ScrollRegion.svelte';
	import { formatTimestamp, timestampAttribute } from '$lib/format';
	import { displayName } from '$lib/names';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	const scope = $derived(
		data.schemaOrganization === null ? 'Shared bases' : displayName(data.schemaOrganization)
	);
	const selected = $derived(data.schemaOrganization?.name ?? '');
	const firstPage = $derived(!page.url.searchParams.get('cursor'));
	const parents = $derived(
		new Map(data.schemas.map((entry) => [entry.id, `${entry.name} v${entry.version}`]))
	);
	const organizationQuery = $derived(
		selected ? '?organization=' + encodeURIComponent(selected) : ''
	);
</script>

<svelte:head><title>{pageTitle('Schemas', scope)}</title></svelte:head>

<SchemaWorkspace
	owner={data.schemaOrganization}
	roles={data.roles}
	entries={data.schemas}
	filter={data.name}
	latest={data.latest}
	next={data.nextCursor}
	organization={data.organizationChoices.find((choice) => choice.name === data.organization) ??
		data.organizationChoices[0]}
>
	<header class="mb-5 flex flex-wrap items-center justify-between gap-3">
		<h1 class="flex items-center gap-2">
			<Braces size={24} class="shrink-0 text-brand-strong" aria-hidden="true" />Schemas
		</h1>
		<a
			class="action"
			href={resolve('/(app)/schemas') +
				'?' +
				new URLSearchParams({
					organization: selected,
					...(data.latest ? {} : { latest: '1' }),
					...(data.name ? { name: data.name } : {})
				})}>{data.latest ? 'All versions' : 'Latest per name'}</a
		>
	</header>
	<h2 class="m-0 mb-2 border-0 p-0 text-base font-semibold wrap-anywhere">
		{data.schemaOrganization ? scope + ' schemas' : scope}
	</h2>
	<p class="mt-0 mb-4 text-sm text-app-muted">
		{data.schemaOrganization === null
			? 'Every organization can view these versions. Open an organization to publish an independent base.'
			: 'Start a base from scratch or extend an exact version. Catalogs and collection pins keep their assigned versions until you change them.'}
	</p>
	{#if data.name}<p class="mb-4 flex flex-wrap gap-3 text-sm">
			Filtered by {data.name}<a href={resolve('/(app)/schemas') + '?organization=' + selected}
				>Clear</a
			>
		</p>{/if}
	<PageExpiredNotice />

	{#if data.schemas.length > 0}
		<ScrollRegion label="Published schema versions">
			<table class="w-full border-collapse text-left text-sm">
				<caption class="sr-only">Published schema versions</caption>
				<thead class="text-xs text-app-muted @max-xl:sr-only"
					><tr class="border-b border-app-line">
						<th scope="col" class="px-4 py-3 font-semibold">Schema</th><th
							scope="col"
							class="px-4 py-3 font-semibold">Version</th
						><th scope="col" class="px-4 py-3 font-semibold">Extends</th><th
							scope="col"
							class="px-4 py-3 font-semibold">Published</th
						>
					</tr></thead
				>
				<tbody>
					{#each data.schemas as entry, index (entry.id)}
						{@const detail =
							resolve('/(app)/schemas/[id=uuid]', { id: entry.id }) + organizationQuery}
						<!-- The first series on a later page can continue from the previous page. -->
						{@const newest =
							data.latest ||
							((firstPage || index > 0) && data.schemas[index - 1]?.name !== entry.name)}
						<tr
							class="border-b border-app-line align-top last:border-0 @max-xl:grid @max-xl:grid-cols-[minmax(0,1fr)_auto] @max-xl:gap-x-3 @max-xl:gap-y-2 @max-xl:p-4 @max-xl:[&>*]:p-0"
						>
							<th scope="row" class="px-4 py-3 font-semibold wrap-anywhere"
								><a href={detail}>{entry.name}</a>
								{#if newest && entry.version > 1 && (data.latest || !data.name)}
									<a
										class="mt-1 block w-fit text-xs font-normal"
										href={resolve('/(app)/schemas') +
											'?' +
											new URLSearchParams({ organization: selected, name: entry.name })}>History</a
									>
								{/if}
							</th>
							<td class="px-4 py-3">
								<div class="flex flex-wrap items-center gap-2">
									<span class="mono">v{entry.version}</span>
									{#if newest}<Badge tone="accent">Latest</Badge>{/if}
								</div>
								<a
									class="mt-1 block w-fit text-xs"
									href={detail + (selected ? '&' : '?') + 'view=uses'}
									aria-label={'Used by · ' + entry.name + ' v' + entry.version}>Used by</a
								>
							</td>
							<td class="px-4 py-3 wrap-anywhere @max-xl:col-span-2 @max-xl:text-xs"
								>{#if entry.extendsId}<a
										href={resolve('/(app)/schemas/[id=uuid]', { id: entry.extendsId }) +
											(parents.has(entry.extendsId) ? organizationQuery : '')}
										>{parents.get(entry.extendsId) ?? 'View parent schema'}</a
									>{:else}<span class="text-app-muted">Base schema</span>{/if}</td
							>
							<td class="px-4 py-3 wrap-anywhere @max-xl:col-span-2 @max-xl:text-xs"
								><span class="hidden @max-xl:inline">Published </span><time
									datetime={timestampAttribute(entry.createdAt)}
									>{formatTimestamp(entry.createdAt)}</time
								><span class="mt-1 block text-xs text-app-muted @max-xl:ml-1 @max-xl:inline"
									>by {entry.createdBy}</span
								></td
							>
						</tr>
					{/each}
				</tbody>
			</table>
		</ScrollRegion>
	{:else}
		<div
			class="grid justify-items-center gap-3 rounded-card border border-dashed border-app-line-strong px-4 py-12 text-center text-sm"
		>
			<span class="grid size-11 place-items-center rounded-xl bg-brand-soft text-brand-strong"
				><Braces size={22} aria-hidden="true" /></span
			>
			<p class="m-0 font-medium">
				{data.name
					? 'No versions match this name.'
					: firstPage
						? 'No schema versions have been published here.'
						: 'No schema versions on this page.'}
			</p>
			{#if data.name}<a href={resolve('/(app)/schemas') + '?organization=' + selected}
					>Show all schemas</a
				>{:else if firstPage && data.schemaOrganization}
				<p class="m-0 max-w-sm text-app-muted">
					An organization administrator can publish the first version with New schema.
				</p>
			{/if}
		</div>
	{/if}
	<Pager label="Schema pages" next={data.nextCursor} />
</SchemaWorkspace>
