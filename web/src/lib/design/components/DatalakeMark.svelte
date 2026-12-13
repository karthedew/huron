<script lang="ts">
	import { asset } from '$app/paths';
	import { page } from '$app/state';

	let { darkSurface = false }: { darkSurface?: boolean } = $props();
</script>

<!-- Absolute URLs survive navigation to a deeper route. The adjacent label names the site. -->
{#if !darkSurface}
	<img
		src={new URL(asset('/huron-mark.svg'), page.url).href}
		alt=""
		width="32"
		height="32"
		class="size-8 shrink-0 dark:hidden"
	/>
{/if}
<img
	src={new URL(asset('/huron-mark-dark.svg'), page.url).href}
	alt=""
	width="32"
	height="32"
	class={['size-8 shrink-0', !darkSurface && 'hidden dark:block']}
/>
