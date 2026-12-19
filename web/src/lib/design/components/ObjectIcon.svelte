<script lang="ts">
	import { Boxes, Braces, Folder, Layers, Database } from '@lucide/svelte';
	import type { DiscoveryHit } from '$api/types';
	let { kind }: { kind: DiscoveryHit['kind'] } = $props();
	const Icon = $derived(
		kind === 'asset'
			? Database
			: kind === 'schema'
				? Braces
				: kind === 'namespace'
					? Folder
					: kind === 'catalog'
						? Boxes
						: Layers
	);
</script>

<span
	class="grid size-8 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand-strong"
	aria-hidden="true"><Icon size={17} /></span
>
