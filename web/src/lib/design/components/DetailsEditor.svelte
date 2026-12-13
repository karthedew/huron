<script lang="ts">
	import type { SubmitFunction } from '@sveltejs/kit';
	import { modalForm } from './modal-form';
	import { beforeNavigate } from '$app/navigation';
	import { Check, TriangleAlert } from '@lucide/svelte';
	import Field from './ui/Field.svelte';

	type Snapshot = {
		name: string | null;
		description: string | null;
		tag: string;
		id: string;
		csrf: string;
		nameHash: string;
		descriptionHash: string;
		draft: boolean;
	};
	type Attempt = {
		name: string;
		description: string;
		id: string;
		tag: string;
		nameChanged: boolean;
		descriptionChanged: boolean;
		review: boolean;
		message: string;
		invalid: string[];
	};
	let {
		record,
		attempt,
		back,
		metadata = false,
		action,
		endpoint = '',
		oncancel,
		onsave,
		saving = false,
		identifier
	}: {
		record: Snapshot;
		attempt: Attempt | null | undefined;
		back: string;
		metadata?: boolean;
		action: string;
		endpoint?: string;
		oncancel?: () => void;
		onsave?: SubmitFunction;
		saving?: boolean;
		identifier: string;
	} = $props();
	const nameLabel = $derived(metadata ? 'Title' : 'Display name');
	const compare = $derived(!!attempt && (attempt.review || record.tag !== attempt.tag));
	let name = $derived(attempt?.nameChanged ? attempt.name : (record.name ?? ''));
	let description = $derived(
		attempt?.descriptionChanged ? attempt.description : (record.description ?? '')
	);
	let submitting = $state(false);
	let leaving = false;
	beforeNavigate(({ cancel, willUnload }) => {
		if (
			leaving ||
			submitting ||
			saving ||
			(name === (record.name ?? '') && description === (record.description ?? ''))
		)
			return;
		if (willUnload || !confirm('Discard your unsaved changes?')) cancel();
	});
</script>

<section class="max-w-3xl" aria-labelledby={oncancel ? undefined : 'edit-heading'}>
	{#if !oncancel}
		<h2 id="edit-heading" class="m-0 text-lg font-semibold">
			{metadata
				? 'Edit metadata'
				: action === 'saveOrganization'
					? 'Organization settings'
					: 'Catalog settings'}
		</h2>{/if}
	<p class="mt-1 mb-5 text-sm text-app-muted wrap-anywhere">
		{#if metadata}
			{record.draft
				? 'Save a draft now. Complete required fields before activation.'
				: 'Changes must match the collection schema.'}
		{:else}The identifier <code>{identifier}</code> stays the same.{/if}
	</p>
	{#if attempt && record.id !== attempt.id}
		<p role="alert">The original record no longer exists. Return to the previous page.</p>
		{#if oncancel}<button type="button" onclick={oncancel} class="action">Close</button>{:else}<a
				href={back}
				class="action">Close</a
			>{/if}
	{:else if record.name === null || record.description === null}
		<p role="alert">
			This record contains a value that the text editor cannot display in full. Use the CLI to edit
			it.
		</p>
		{#if oncancel}<button type="button" onclick={oncancel} class="action">Close</button>{:else}<a
				href={back}
				class="action">Close</a
			>{/if}
	{:else}
		<form
			method="post"
			action={endpoint + '?/' + action}
			use:modalForm={onsave}
			class="space-y-5"
			onsubmit={(event) => {
				if (onsave) return;
				if (submitting) event.preventDefault();
				submitting = true;
			}}
		>
			{#each ['csrf', 'tag', 'id', 'nameHash', 'descriptionHash'] as key (key)}
				<input
					type="hidden"
					name={key}
					value={record[key as 'csrf' | 'tag' | 'id' | 'nameHash' | 'descriptionHash']}
				/>
			{/each}
			{#if attempt}
				<div
					role="alert"
					class="flex items-start gap-3 rounded-md border border-app-warn-line bg-app-warn p-3 text-sm"
				>
					<TriangleAlert size={17} class="mt-0.5 shrink-0" />
					<span
						>{compare && !attempt.review
							? 'This record changed. Review the latest values before saving.'
							: attempt.message}</span
					>
				</div>
			{/if}
			<div class={['grid gap-6', compare && 'lg:grid-cols-2']}>
				{#if compare}
					<div class="min-w-0 rounded-md bg-app-bg p-4 text-sm">
						<h3 class="m-0 mb-4 text-sm font-semibold">Current values</h3>
						<dl class="m-0">
							<dt class="font-medium text-app-muted">{nameLabel}</dt>
							<dd class="m-0 mb-4 whitespace-pre-wrap wrap-anywhere">{record.name || 'Empty'}</dd>
							<dt class="font-medium text-app-muted">Description</dt>
							<dd class="m-0 whitespace-pre-wrap wrap-anywhere">{record.description || 'Empty'}</dd>
						</dl>
					</div>
				{/if}
				<div class="min-w-0 space-y-5">
					{#if compare}<h3 class="m-0 mb-4 text-sm font-semibold">Your changes</h3>{/if}
					<Field
						label={nameLabel}
						name="name"
						bind:value={name}
						required={!record.draft}
						invalid={attempt?.invalid.includes('name')}
						hint={metadata ? 'Use a short title that helps others find this collection.' : ''}
					/>
					<Field
						label="Description"
						name="description"
						bind:value={description}
						multiline
						rows={6}
						required={metadata && !record.draft}
						invalid={attempt?.invalid.includes('description')}
					/>
				</div>
			</div>
			{#if compare}{#key record.tag}<label class="flex items-center gap-2 text-sm"
						><input type="checkbox" required name="review" />I reviewed the current values</label
					>{/key}{/if}
			<div class="flex flex-wrap items-center justify-end gap-2 border-t border-app-line pt-4">
				{#if oncancel}<button type="button" disabled={saving} onclick={oncancel} class="action"
						>Cancel</button
					>
				{:else}<a class="action" href={back} onclick={() => (leaving = true)}>Cancel</a>{/if}
				<button type="submit" class="action-primary" disabled={submitting || saving}
					><Check size={16} />{submitting || saving ? 'Saving…' : 'Save changes'}</button
				>
			</div>
		</form>
	{/if}
</section>
