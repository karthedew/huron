<script lang="ts">
	import { datalakeName } from '$lib/branding';
	import '$design/app.css';
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();
</script>

<svelte:head>
	<meta name="description" content="{datalakeName()} catalog of raw scientific data." />
</svelte:head>

{@render children()}
