<script lang="ts">
	import { resolve } from '$app/paths';
	import DetailsEditor from '$design/components/DetailsEditor.svelte';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form, params }: PageProps = $props();
	const back = $derived(
		resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata', {
			catalog: params.catalog,
			identifier: params.identifier
		})
	);
</script>

<svelte:head><title>{pageTitle('Edit metadata', data.catalog.display_name)}</title></svelte:head>
<DetailsEditor
	record={data.record}
	attempt={form}
	{back}
	action="saveMetadata"
	identifier={data.catalog.name}
	metadata
/>
