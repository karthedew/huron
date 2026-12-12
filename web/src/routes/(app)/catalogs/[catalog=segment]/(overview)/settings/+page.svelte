<script lang="ts">
	import { resolve } from '$app/paths';
	import DetailsEditor from '$design/components/DetailsEditor.svelte';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form, params }: PageProps = $props();
	const back = $derived(
		resolve('/(app)/catalogs/[catalog=segment]/(overview)', { catalog: params.catalog })
	);
</script>

<svelte:head><title>{pageTitle('Edit catalog', data.catalog.display_name)}</title></svelte:head>
<DetailsEditor
	record={data.record}
	attempt={form}
	{back}
	action="saveCatalog"
	identifier={data.catalog.name}
/>
