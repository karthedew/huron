<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { Draft, SignedForm } from '$lib/server/asset-forms';
	let {
		signed,
		form,
		label,
		query = '',
		children
	}: {
		signed: SignedForm;
		form: Draft | null;
		label: string;
		query?: string;
		children?: Snippet<[Record<string, string>]>;
	} = $props();
	const draft = $derived(form?.action === signed.action ? form : null);
	let pending = $state(false);
</script>

<form
	method="post"
	action={'?/' + signed.action + query}
	class="grid min-w-0 max-w-2xl gap-4"
	onsubmit={(event) => {
		if (pending) event.preventDefault();
		pending = true;
	}}
>
	<input type="hidden" name="csrf" value={signed.csrf} />
	<input type="hidden" name="id" value={signed.id} />
	<input type="hidden" name="tag" value={signed.tag} />
	<input type="hidden" name="subject" value={signed.subject} />
	{#if draft}
		<p role="alert" class="m-0 rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
			{draft.message}
		</p>
	{/if}
	{@render children?.(draft?.values ?? {})}
	{#if draft?.review}<label class="flex items-start gap-2 text-sm"
			><input type="checkbox" name="review" required class="mt-1" />I reviewed my changes against
			the current record.</label
		>{/if}
	<div>
		<button
			type="submit"
			disabled={pending}
			class={[
				'action',
				signed.action !== 'unlink' && signed.action !== 'cancel' && 'action-primary'
			]}>{label}</button
		>
	</div>
</form>
