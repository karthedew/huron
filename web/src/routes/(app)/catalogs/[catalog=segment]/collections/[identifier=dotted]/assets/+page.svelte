<script lang="ts">
	import { resolve } from '$app/paths';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import Pager from '$design/components/Pager.svelte';
	import AssetForm from '$design/components/AssetForm.svelte';
	import Field from '$design/components/ui/Field.svelte';
	import { pageTitle } from '$lib/title';
	import { parentPath, identifierInCatalog } from '$lib/explorer';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const namespace = $derived(parentPath(identifierInCatalog(data.collection.identifier)));
	const mappings = $derived(
		resolve('/(app)/schemas/[id=uuid]/mappings', { id: data.current.schema })
	);
</script>

<svelte:head><title>{pageTitle('Assets', data.collection.identifier)}</title></svelte:head>
<section class="space-y-4 wrap-anywhere">
	<h2>Collection description</h2>
	<p class="text-sm">
		A description keeps the metadata and field mapping for one collection revision.
	</p>
	<div class="flex flex-wrap gap-4 text-sm">
		<a
			href={resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets', {
				catalog: data.catalog.name,
				path: namespace
			})}>View namespace descriptions</a
		>
		<a href={mappings}>View field mappings</a>
	</div>
	{#if data.current.draft}<p>Activate the collection before you capture its metadata.</p>
	{:else if data.capture}
		<PageExpiredNotice />
		<h3>Capture revision {data.current.version}</h3>
		{#if data.choices.length}
			<AssetForm signed={data.capture} {form} label="Capture description">
				{#snippet children(values)}
					<label class="block min-w-0 text-sm font-medium"
						>Field mapping
						<select name="mapping" class="form-control mt-1" required>
							<option value="" disabled selected={!values.mapping}>Choose a mapping</option>
							{#if values.mapping && !data.choices.some((c) => c.id === values.mapping)}<option
									selected
									value={values.mapping}>Previously selected · {values.mapping}</option
								>{/if}
							{#each data.choices as option (option.id)}<option
									value={option.id}
									selected={values.mapping === option.id}>v{option.version} · {option.id}</option
								>{/each}
						</select></label
					>
					<Field name="level" label="Processing level" max={128} value={values.level} required />
				{/snippet}
			</AssetForm>
			<Pager label="Mapping options" next={data.next} />
		{:else}<p>
				No field mappings for this schema version. Ask a schema administrator to publish one.
			</p>{/if}
	{:else}<p class="text-sm">Only catalog administrators can capture descriptions.</p>{/if}
</section>
