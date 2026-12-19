<script lang="ts">
	import Hierarchy from '$design/components/Hierarchy.svelte';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
</script>

<svelte:head><title>{pageTitle('Assets', data.path ?? data.catalog.name)}</title></svelte:head>
<Hierarchy {data} {form} />
