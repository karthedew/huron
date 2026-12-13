<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import {
		ChevronDown,
		CircleCheck,
		Pencil,
		Plus,
		Settings,
		SlidersHorizontal
	} from '@lucide/svelte';
	import { onMount } from 'svelte';
	import { tasks } from '$lib/management';
	import type { ToolbarAction } from '$lib/toolbar';
	import CopyIdentifier from './CopyIdentifier.svelte';
	import { HeaderMenu } from './header-menu.svelte';

	let {
		title,
		identifier,
		actions
	}: {
		title: string;
		identifier: string;
		actions: ToolbarAction[];
	} = $props();

	const menu = new HeaderMenu();
	const edits = {
		saveOrganization: 'Edit organization',
		saveCatalog: 'Edit catalog',
		saveMetadata: 'Edit metadata'
	};
	const items = $derived(
		actions.map((action) => {
			if ('edit' in action)
				return { action, label: edits[action.edit], href: action.href, icon: Pencil };
			const { task, ...location } = action;
			return {
				action,
				label: task === 'metadata' ? 'Update fields' : tasks[task][0],
				href:
					resolve('/(app)/manage/[task=segment]', { task }) + '?' + new URLSearchParams(location),
				icon:
					task === 'policy'
						? SlidersHorizontal
						: task === 'metadata'
							? Pencil
							: task === 'activate'
								? CircleCheck
								: Plus
			};
		})
	);
	// Standalone editors already display the form, including its field IDs.
	const editing = $derived(
		items.some(
			(item) => 'edit' in item.action && new URL(item.href, page.url).pathname === page.url.pathname
		)
	);
	let ready = $state(false);
	let selected = $state.raw<(typeof items)[number] | null>(null);
	onMount(() => {
		ready = true;
	});
	afterNavigate(() => {
		menu.close();
		selected = null;
	});

	function choose(event: MouseEvent, item: (typeof items)[number]) {
		if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey)
			return;
		event.preventDefault();
		menu.close();
		menu.details?.querySelector('summary')?.focus();
		selected = item;
	}
</script>

<svelte:window onkeydown={menu.keydown} onclick={menu.clickOutside} />
<div class="relative flex min-w-0 items-start justify-between gap-3">
	<div class="relative flex min-w-0 items-start gap-2">
		<h1 class="m-0 min-w-0 text-xl leading-8 font-semibold wrap-anywhere">{title}</h1>
		<CopyIdentifier value={identifier} />
	</div>
	{#if items.length && !editing}
		<details
			class="group relative shrink-0"
			bind:open={menu.open}
			bind:this={menu.details}
			onfocusout={menu.focusOut}
		>
			<summary class="action no-marker" data-ready={ready}>
				<Settings size={15} aria-hidden="true" />Settings
				<ChevronDown size={14} aria-hidden="true" class="text-app-muted group-open:rotate-180" />
			</summary>
			<div
				class="absolute top-full right-0 z-30 mt-1.5 grid w-56 max-w-[calc(100vw-3rem)] gap-0.5 rounded-lg border border-app-line bg-app-raised p-1.5 shadow-menu"
			>
				{#each items as item (item.label)}
					<a
						href={item.href}
						data-sveltekit-preload-data="off"
						aria-haspopup={ready ? 'dialog' : undefined}
						class="flex min-h-10 items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium wrap-anywhere text-app-fg no-underline hover:bg-app-sidebar-hover focus-visible:bg-app-sidebar-hover"
						onclick={(event) => choose(event, item)}
					>
						<item.icon size={16} class="shrink-0 text-app-muted" aria-hidden="true" />{item.label}
					</a>
				{/each}
			</div>
		</details>
	{/if}
</div>

{#if selected}
	{#await import('./ResourceDialog.svelte')}
		<span role="status" class="text-sm text-app-muted">Opening {selected.label}…</span>
	{:then module}
		<module.default
			action={selected.action}
			label={selected.label}
			href={selected.href}
			{identifier}
			close={() => (selected = null)}
		/>
	{:catch}
		<a href={selected.href} data-sveltekit-reload>Open {selected.label} on its own page</a>
	{/await}
{/if}
