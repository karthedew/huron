<script lang="ts">
	import { resolve } from '$app/paths';
	import type { PublicationReview } from '$lib/management';
	import SchemaChanges from './SchemaChanges.svelte';
	import SchemaTable from './SchemaTable.svelte';

	let {
		review,
		org,
		options,
		values,
		confirmation
	}: {
		review: PublicationReview;
		org: string;
		options: { id: string; label: string }[];
		values: Record<string, string>;
		confirmation: string;
	} = $props();
	const comparison = $derived(review.comparison);
	const parent = $derived(options.find((o) => o.id === values.parent)?.label ?? values.parent);
</script>

{#each ['name', 'inheritance', 'parent', 'document'] as name (name)}
	<input type="hidden" {name} value={values[name]} />
{/each}
<input type="hidden" name="confirmation" value={confirmation} />

<section
	class="rounded-card border border-app-line bg-app-card p-4 text-sm"
	aria-labelledby="impact"
>
	<h2 class="m-0 border-0 p-0 text-base wrap-anywhere" id="impact">
		{values.name} v{comparison.current}
	</h2>
	<p class="my-2 wrap-anywhere text-app-muted">
		{parent ? 'Extends ' + parent : 'Independent base schema'}
	</p>
	<p role="status" class="my-2">Validation passed. This version has not been published.</p>
	{#if review.latest_id}
		<p class="mt-4 mb-2">
			Direct uses of
			<a
				href={resolve('/(app)/schemas/[id=uuid]', { id: review.latest_id }) +
					'?view=uses' +
					(org ? '&organization=' + encodeURIComponent(org) : '')}>v{comparison.previous}</a
			>
		</p>
		<dl class="m-0 grid grid-cols-3 gap-3">
			{#each [['Catalogs', review.catalogs], ['Collection pins', review.pins], ['Child versions', review.children]] as [label, count] (label)}
				<div class="min-w-0">
					<dt class="text-xs wrap-anywhere text-app-muted">{label}</dt>
					<dd class="m-0 text-xl font-medium">{count}</dd>
				</div>
			{/each}
		</dl>
	{/if}
	<p class="mb-0 text-app-muted">
		Publication is permanent. Existing catalogs, collection pins and child versions stay unchanged.
		{#if values.name === 'huron-base'}
			{org
				? 'New catalogs use this version by default.'
				: 'Organizations without a local huron-base use this default for new catalogs.'}
		{/if}
	</p>
</section>

{#if comparison.previous}
	<section aria-labelledby="changes">
		<h2 class="mt-0 border-0 p-0 text-base" id="changes">
			Changes from v{comparison.previous} to v{comparison.current}
		</h2>
		<SchemaChanges {comparison} />
	</section>
{/if}

<section class="min-w-0" aria-labelledby="resolved-preview">
	<h2 id="resolved-preview" class="mt-0 text-base">Resolved preview</h2>
	<SchemaTable label="Preview fields" schema={review.resolved} />
	<details class="mt-3">
		<summary class="w-fit cursor-pointer text-sm font-semibold">Authored document</summary>
		<pre class="mb-0 text-xs whitespace-pre-wrap wrap-anywhere"><code>{values.document}</code></pre>
	</details>
</section>
