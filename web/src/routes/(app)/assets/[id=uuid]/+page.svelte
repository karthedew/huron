<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { MappingRef } from '$api/types';
	import AssetForm from '$design/components/AssetForm.svelte';
	import CopyText from '$design/components/CopyText.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import Field from '$design/components/ui/Field.svelte';
	import { pageTitle } from '$lib/title';
	import { formatTimestamp } from '$lib/format';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const item = $derived(data.item);
	const type = {
		collection: 'Collection',
		icechunk: 'Icechunk repository',
		iceberg: 'Iceberg table'
	};
	const labels = {
		equivalent: 'Equivalent to',
		derived_from: 'Derived from',
		related: 'Related to'
	};
	const route = $derived(resolve('/(app)/assets/[id=uuid]', { id: item.id }));
	function mapping(ref: MappingRef) {
		return (
			resolve('/(app)/schemas/[id=uuid]/mappings', { id: ref.schema_id }) + '?mapping=' + ref.id
		);
	}
</script>

<svelte:head><title>{pageTitle(item.reference, 'Assets')}</title></svelte:head>
<div
	class="mx-auto max-w-4xl space-y-5 rounded-card border border-app-line bg-app-card p-4 wrap-anywhere sm:p-6"
>
	<a
		href={resolve(
			'/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets',
			data.location
		)}
		class="text-sm">{data.location.catalog}.{data.location.path} · Descriptions</a
	>
	{#if page.url.searchParams.get('saved') === '1'}<p
			role="status"
			class="text-sm font-semibold text-app-success"
		>
			Changes saved.
		</p>{/if}
	<header class="space-y-2">
		<p class="m-0 text-sm font-semibold text-app-muted">{type[item.kind]} · {item.level}</p>
		<h1>{item.reference}</h1>
		<p class="text-sm">Asset ID · <CopyText label="Asset ID" value={item.id} /></p>
	</header>
	<dl class="grid gap-4 text-sm sm:grid-cols-2">
		<div>
			<dt class="text-app-muted">Captured by</dt>
			<dd class="m-0">{item.created_by} · {formatTimestamp(item.created_at)}</dd>
		</div>
		<div>
			<dt class="text-app-muted">{item.kind === 'collection' ? 'Collection' : 'Link'} revision</dt>
			<dd class="m-0">{item.revision}</dd>
		</div>
		<div>
			<dt class="text-app-muted">Descriptive schema</dt>
			<dd class="m-0">
				<a href={resolve('/(app)/schemas/[id=uuid]', { id: data.mapping.schema_id })}
					>{data.mapping.schema_id}</a
				>
			</dd>
		</div>
		<div>
			<dt class="text-app-muted">Field mapping</dt>
			<dd class="m-0">
				<a href={mapping(data.mapping)}>v{data.mapping.version} · {data.mapping.id}</a>
			</dd>
		</div>
	</dl>
	<details class="rounded-md border border-app-line p-4">
		<summary class="cursor-pointer text-sm font-semibold text-brand-strong"
			>Captured metadata</summary
		>
		<pre
			class="mt-3 mb-0 rounded-md bg-app-code p-3 text-sm whitespace-pre-wrap">{data.metadata}</pre>
	</details>
	<section class="space-y-4">
		<h2>Relationships</h2>
		<PageExpiredNotice />
		{#if data.selected}<a href={route} class="text-sm">All relationships</a>{/if}
		{#each data.relationships as edge (edge.id)}
			<article class="space-y-3 rounded-md border border-app-line p-4 text-sm">
				{#snippet endpoint(id: string, ref: MappingRef)}
					<p class="m-0">
						{#if id === item.id}<strong>This asset</strong>{:else}<a
								href={resolve('/(app)/assets/[id=uuid]', { id })}>{id}</a
							>{/if}
						· <a href={mapping(ref)}>Mapping v{ref.version}</a>
					</p>
				{/snippet}
				{@render endpoint(edge.source_id, edge.source_mapping)}
				<h3>{labels[edge.relation]}</h3>
				{@render endpoint(edge.target_id, edge.target_mapping)}
				<p class="mb-0 border-t border-app-line pt-3">{edge.evidence}</p>
				<p class="text-xs text-app-muted">{edge.created_by} · {formatTimestamp(edge.created_at)}</p>
				<a href={route + '?relationship=' + edge.id} class="text-xs">Relationship {edge.id}</a>
			</article>
		{:else}<p class="text-sm text-app-muted">No visible relationships.</p>{/each}
		<Pager label="Relationship pages" next={data.next} />
		{#if data.assertion}
			<details open={form?.action === 'relate'} class="rounded-md border border-app-line p-4">
				<summary class="cursor-pointer text-sm font-semibold text-brand-strong"
					>Add a relationship</summary
				>
				<p class="text-sm">
					You must administer both catalogs. Choose how this asset relates to the target.
				</p>
				<AssetForm signed={data.assertion} {form} label="Save relationship">
					{#snippet children(values)}
						<label class="block text-sm font-medium"
							>Relationship
							<select class="form-control mt-1" name="relation"
								>{#each Object.entries(labels) as [key, label] (key)}<option
										value={key}
										selected={key === values.relation}>{label}</option
									>{/each}</select
							></label
						>
						<Field name="target" label="Target asset ID" max={36} required value={values.target} />
						<Field
							name="evidence"
							label="Evidence"
							required
							max={4096}
							value={values.evidence}
							hint="Explain the connection in one line."
						/>
					{/snippet}
				</AssetForm>
			</details>
		{/if}
	</section>
</div>
