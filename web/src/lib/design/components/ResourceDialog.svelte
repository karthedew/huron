<script lang="ts">
	import { invalidate, preloadData } from '$app/navigation';
	import { X } from '@lucide/svelte';
	import type { SubmitFunction } from '@sveltejs/kit';
	import { onMount, tick, type ComponentProps } from 'svelte';
	import { tasks } from '$lib/management';
	import type { ToolbarAction } from '$lib/toolbar';
	import DetailsEditor from './DetailsEditor.svelte';
	import ManagementForm, {
		type ManagementData,
		type ManagementResult
	} from './ManagementForm.svelte';

	let {
		action,
		label,
		href,
		identifier,
		close
	}: {
		action: ToolbarAction;
		label: string;
		href: string;
		identifier: string;
		close: () => void;
	} = $props();

	type Details = ComponentProps<typeof DetailsEditor>;
	let dialog: HTMLDialogElement;
	let record = $state.raw<Details['record']>();
	let attempt = $state.raw<Details['attempt']>();
	let data = $state.raw<ManagementData>();
	let form = $state.raw<ManagementResult | null>(null);
	let saving = $state(false);
	let problem = $state('');
	const loadError = 'Couldn’t load the current values.';

	// Use the same server load as the standalone editor. Reopening a form or reviewing a
	// conflict needs a fresh version and CSRF binding, even if we just preloaded this URL.
	async function load() {
		try {
			await invalidate(href);
			const result = await preloadData(href);
			problem = '';
			if (result.type !== 'loaded' || result.status !== 200) {
				problem = loadError;
			} else if ('edit' in action) {
				record = result.data.record;
			} else if (data && data.id !== result.data.id) {
				problem = 'The original record no longer exists. Close this form and check the new record.';
				data = undefined;
			} else {
				data = result.data as ManagementData;
			}
		} catch {
			problem = loadError;
		}
	}

	onMount(() => {
		dialog.showModal();
		void load().then(async () => {
			await tick();
			if (dialog?.open)
				dialog
					.querySelector<HTMLElement>(
						'input:not([type=hidden]):enabled,textarea,button[type=submit]'
					)
					?.focus();
		});
		return () => dialog?.close();
	});

	function dismiss() {
		if (!saving) dialog.close();
	}

	const save: SubmitFunction = ({ cancel }) => {
		if (saving) return cancel();
		saving = true;
		return async ({ result, update }) => {
			try {
				if (result.type === 'error' && (!result.status || result.status >= 500)) {
					problem = 'Save status unknown. Check the current values before trying again.';
					dialog?.scrollTo(0, 0);
					return;
				}
				problem = '';
				if (result.type !== 'failure') {
					await update();
					return;
				}
				if ('edit' in action) attempt = result.data as Details['attempt'];
				else form = result.data as ManagementResult;
				if (result.status === 412 || result.status === 428 || result.status >= 500) await load();
				await tick();
				dialog?.scrollTo(0, 0);
			} finally {
				saving = false;
			}
		};
	};
</script>

<dialog
	bind:this={dialog}
	aria-labelledby="settings-heading"
	onclose={close}
	oncancel={(event) => {
		if (saving) event.preventDefault();
	}}
	class="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-xl overflow-y-auto overscroll-contain rounded-xl border border-app-line bg-app-card p-5 text-app-fg shadow-menu backdrop:bg-black/50 sm:p-6"
>
	<div class="mb-5 flex items-start justify-between gap-3 border-b border-app-line pb-4">
		<div class="min-w-0">
			<h2 id="settings-heading" class="m-0 border-0 p-0 text-lg font-semibold">{label}</h2>
			<p class="mono mt-1 mb-0 text-xs wrap-anywhere text-app-muted">{identifier}</p>
		</div>
		<button
			type="button"
			aria-label="Close"
			class="grid size-8 shrink-0 place-items-center rounded-md border border-transparent text-app-muted hover:bg-app-code hover:text-app-fg"
			disabled={saving}
			onclick={dismiss}><X size={18} /></button
		>
	</div>
	{#if problem}
		<p role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
			{problem}
			<a {href} target="_blank" rel="noopener" data-sveltekit-reload>Open the form in a new tab</a>
		</p>
	{/if}
	{#if 'edit' in action && record}
		<DetailsEditor
			{record}
			{attempt}
			{identifier}
			endpoint={href}
			action={action.edit}
			metadata={action.edit === 'saveMetadata'}
			back={href}
			oncancel={dismiss}
			onsave={save}
			{saving}
		/>
	{:else if 'task' in action && data}
		<p class="mt-0 mb-5 text-sm leading-6 text-app-muted">{tasks[action.task][2]}</p>
		<ManagementForm {data} {form} back={href} oncancel={dismiss} onsave={save} {saving} />
	{:else if !problem}
		<p role="status">Loading…</p>
	{/if}
</dialog>
