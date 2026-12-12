<script lang="ts">
	let {
		name,
		label,
		value = $bindable(''),
		multiline = false,
		hint = '',
		required = false,
		invalid = false,
		placeholder = '',
		max = 65536,
		rows = 4
	}: {
		name: string;
		label: string;
		value?: string;
		multiline?: boolean;
		hint?: string;
		required?: boolean;
		invalid?: boolean;
		placeholder?: string;
		max?: number;
		rows?: number;
	} = $props();
</script>

<div class="min-w-0 space-y-1.5">
	<label class="block text-sm font-medium" for={name}
		>{label}{#if required}<span aria-hidden="true" class="text-app-danger"> *</span>{/if}</label
	>
	{#if multiline}
		<textarea
			class="form-control resize-y"
			id={name}
			{name}
			{rows}
			bind:value
			maxlength={max}
			{required}
			{placeholder}
			aria-invalid={invalid}
			aria-describedby={hint || invalid ? name + '-help' : undefined}
		></textarea>
	{:else}
		<input
			class="form-control"
			id={name}
			{name}
			bind:value
			maxlength={max}
			{required}
			{placeholder}
			aria-invalid={invalid}
			aria-describedby={hint || invalid ? name + '-help' : undefined}
		/>
	{/if}
	{#if hint || invalid}<p
			id={name + '-help'}
			class={['m-0 text-xs', invalid ? 'text-app-danger' : 'text-app-muted']}
		>
			{invalid ? 'Check this value. ' : ''}{hint}
		</p>{/if}
</div>
