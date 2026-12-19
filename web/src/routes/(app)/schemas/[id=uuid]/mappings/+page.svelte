<script lang="ts">
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import AssetForm from '$design/components/AssetForm.svelte';
	import CopyText from '$design/components/CopyText.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import Field from '$design/components/ui/Field.svelte';
	import { pageTitle } from '$lib/title';
	import { formatTimestamp } from '$lib/format';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const schema = $derived(data.schema);
	const route = $derived(resolve('/(app)/schemas/[id=uuid]/mappings', { id: schema.id }));
	const selected = $derived(data.selected);
</script>

<svelte:head><title>{pageTitle('Field mappings', schema.name)}</title></svelte:head>
<div
	class="mx-auto max-w-4xl space-y-5 rounded-card border border-app-line bg-app-card p-4 wrap-anywhere sm:p-6"
>
	<a href={resolve('/(app)/schemas/[id=uuid]', { id: schema.id })} class="text-sm"
		>Back to {schema.name} v{schema.version}</a
	>
	<h1>Field mappings</h1>
	<p class="text-sm text-app-muted">
		Each version connects descriptive fields to concept IDs. Existing descriptions keep their
		original mapping.
	</p>
	<PageExpiredNotice />
	{#if page.url.searchParams.get('saved') === '1'}<p
			role="status"
			class="text-sm font-semibold text-app-success"
		>
			Mapping published.
		</p>{/if}
	{#if selected}
		<h2>Mapping v{selected.version}</h2>
		<CopyText label="Mapping ID" value={selected.id} />
		<p class="text-sm text-app-muted">
			{selected.created_by} · {formatTimestamp(selected.created_at)}
		</p>
		<pre class="rounded-md bg-app-code p-4 text-sm whitespace-pre-wrap">{selected.fields}</pre>
		<a href={route}>All mappings</a>
	{:else if data.versions.length}
		<ul class="m-0 list-none divide-y divide-app-line rounded-md border border-app-line p-0">
			{#each data.versions as version (version.id)}
				<li class="grid gap-1 px-4 py-3 text-sm">
					<a class="font-semibold" href={route + '?mapping=' + version.id}
						>Mapping v{version.version} · {version.id}</a
					>
					<span class="text-xs text-app-muted"
						>{version.created_by} · {formatTimestamp(version.created_at)}</span
					>
				</li>
			{/each}
		</ul>
		<Pager label="Mapping pages" next={data.next} />
	{:else}<p>No mappings for this schema version.</p>{/if}
	{#if data.publish}
		<section class="space-y-4 border-t border-app-line pt-5">
			<h2>Publish mapping v{data.latest + 1}</h2>
			<AssetForm signed={data.publish} {form} label="Publish mapping">
				{#snippet children(values)}
					<Field
						name="document"
						label="Fields and concept IDs (JSON object)"
						hint="Use field names from this schema and a concept ID for each value."
						placeholder={'{"title": "observation:title"}'}
						value={values.document}
						required
						multiline
						rows={6}
					/>
				{/snippet}
			</AssetForm>
		</section>
	{/if}
</div>
