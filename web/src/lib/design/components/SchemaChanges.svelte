<script lang="ts">
	import type { SchemaComparison } from '$api/types';

	let { comparison }: { comparison: SchemaComparison } = $props();
</script>

<!-- The API shortens long paths, so two paths can have the same display text. -->
{#each comparison.items as item}
	<article class="@container border-t border-app-line py-4 text-sm">
		<h3 class="mt-0 text-sm">{item.action} <code class="wrap-anywhere">{item.path}</code></h3>
		<dl class="m-0 grid min-w-0 gap-3 @md:grid-cols-2">
			{#each [['Before', item.before], ['After', item.after]] as [label, value] (label)}
				<div class="min-w-0 rounded-md bg-app-bg p-3">
					<dt class="mb-1 text-xs text-app-muted">{label}</dt>
					<dd class="m-0 font-mono wrap-anywhere">{value || 'Absent'}</dd>
				</div>
			{/each}
		</dl>
	</article>
{:else}
	<p class="text-sm text-app-muted">
		{comparison.previous
			? 'No resolved rules changed.'
			: 'There is no earlier version of this schema.'}
	</p>
{/each}
{#if comparison.truncated}<p>Showing the first 200 changes.</p>{/if}
