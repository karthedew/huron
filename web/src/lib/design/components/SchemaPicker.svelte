<script lang="ts">
	import Field from './ui/Field.svelte';

	let {
		options,
		more,
		selected,
		task,
		current = ''
	}: {
		options: { id: string; label: string }[];
		more: boolean;
		selected: string;
		task: 'schema' | 'assign' | 'pin';
		current?: string;
	} = $props();
	const parent = $derived(task === 'schema');
	const custom = $derived(!!selected && !options.some((option) => option.id === selected));
</script>

<div class="version-picker min-w-0">
	<label class="block text-sm font-medium">
		{parent ? 'Parent schema' : 'Schema version'}
		<select
			class="form-control mt-1.5"
			name={parent ? 'parent' : 'schema'}
			required={task === 'assign'}
		>
			<option value="" selected={!selected}>
				{task === 'pin' ? 'Follow catalog schema' : 'Choose a version'}
			</option>
			{#each options as option (option.id)}
				<option value={option.id} selected={selected === option.id}>
					{option.label}{option.id === current ? ' (current)' : ''}
				</option>
			{/each}
			{#if more || custom}
				<option value="other" selected={custom}>Enter another version ID</option>
			{/if}
		</select>
	</label>
	{#if more || custom}
		<div class="version-id mt-3">
			<Field
				name="versionId"
				label="Version ID"
				max={36}
				value={custom && selected !== 'other' ? selected : ''}
				hint="Copy the Version ID from the schema page."
			/>
		</div>
	{/if}
</div>

<style>
	.version-picker:not(:has(option[value='other']:checked)) .version-id {
		display: none;
	}
</style>
