<script lang="ts">
	import type { SchemaDraft } from '$lib/management';
	import Field from './ui/Field.svelte';
	import SchemaPicker from './SchemaPicker.svelte';

	let {
		latest,
		options,
		more,
		values,
		platform,
		conflict
	}: {
		latest: SchemaDraft | null;
		options: { id: string; label: string }[];
		more: boolean;
		values: Record<string, string>;
		platform: boolean;
		conflict: boolean;
	} = $props();
	const parent = $derived(values.parent ?? latest?.parent ?? '');
	const root = $derived(latest?.name === 'huron-base');
	const extend = $derived(
		!root && (values.inheritance ? values.inheritance === 'extend' : !!parent || platform)
	);
	const initial = '{\n  "type": "object",\n  "properties": {}\n}';
</script>

{#if latest}
	<input type="hidden" name="name" value={latest.name} />
	{#if conflict}
		<details class="rounded-card border border-app-line p-3 text-sm">
			<summary class="cursor-pointer font-medium">Current rules in v{latest.version}</summary>
			<p class="wrap-anywhere text-app-muted">
				{latest.parent
					? 'Extends ' + (options.find((o) => o.id === latest.parent)?.label ?? latest.parent)
					: 'No parent'}
			</p>
			<pre class="m-0 text-xs whitespace-pre-wrap wrap-anywhere"><code>{latest.document}</code
				></pre>
		</details>
	{/if}
{:else}
	<Field
		name="name"
		label="Schema name"
		value={values.name}
		required
		max={63}
		hint="Use lowercase letters, numbers, hyphens or underscores. Start with a letter or number."
	/>
{/if}

{#if root}
	<input type="hidden" name="inheritance" value="base" />
	<p class="text-sm text-app-muted">
		huron-base has no parent.
		{platform
			? 'Organizations without a local huron-base use this default for new catalogs.'
			: 'New catalogs use its latest version by default.'}
	</p>
{:else}
	<fieldset class="inheritance min-w-0 space-y-3">
		<legend class="mb-2 text-sm font-medium">Inheritance</legend>
		<div class="grid min-w-0 gap-3 sm:grid-cols-2">
			{#each [['base', latest ? 'No parent' : 'Start from scratch', platform ? 'Only huron-base can have no parent.' : 'Use only the rules in this document.'], ['extend', 'Extend an existing version', 'Inherit rules from one exact version.']] as [key, label, hint] (key)}
				<label
					class="flex cursor-pointer items-start gap-2 rounded-card border border-app-line-strong p-3 text-sm has-checked:border-brand-strong has-checked:bg-brand-soft"
				>
					<input
						type="radio"
						name="inheritance"
						aria-label={label}
						aria-describedby={'hint-' + key}
						class="mt-1 shrink-0 accent-brand-strong"
						value={key}
						checked={extend === (key === 'extend')}
					/>
					<span
						><span class="font-medium">{label}</span>
						<span id={'hint-' + key} class="mt-1 block text-xs text-app-muted">{hint}</span>
					</span>
				</label>
			{/each}
		</div>
		<div class="parent min-w-0">
			<SchemaPicker task="schema" {options} {more} selected={parent} />
		</div>
	</fieldset>
{/if}
<div class="[&_textarea]:font-mono">
	<Field
		name="document"
		label="Schema document (JSON)"
		multiline
		rows={10}
		value={values.document ?? latest?.document ?? initial}
		required
		hint="Enter the rules you author here. The review includes inherited rules."
	/>
</div>

<style>
	.inheritance:not(:has(input[value='extend']:checked)) .parent {
		display: none;
	}
</style>
