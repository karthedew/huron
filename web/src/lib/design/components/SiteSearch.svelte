<script lang="ts">
	import { onDestroy } from 'svelte';
	import { resolve } from '$app/paths';
	import { resultHref } from '$lib/discovery';
	import type { DiscoveryHit } from '$api/types';
	import { Search as SearchIcon } from '@lucide/svelte';
	import { MAX_TEXT_LENGTH, tidySearchForm } from '$lib/search';

	interface Props {
		/** The central Search page it submits to, without a query. */
		action: string;
		/** An optional context name; the application shell uses a global Search label. */
		name: string | null;
		/** The text of the search a search page shows, else `''`. */
		q: string;
		org?: string;
	}

	let { action, name, q, org }: Props = $props();
	let input: HTMLInputElement;
	let entry = $derived(q);
	let panel = $state<HTMLDivElement>();
	let hits = $state<DiscoveryHit[]>([]);
	let text = $state('');
	let failed = $state(false);
	let busy = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let request: AbortController | undefined;

	function close() {
		clearTimeout(timer);
		request?.abort();
		hits = [];
		text = '';
		failed = false;
		busy = false;
	}
	onDestroy(close);

	function suggest() {
		close();
		const term = input.value.trim();
		if (!org || term.length < 2 || term.length > MAX_TEXT_LENGTH) return;
		text = term;
		busy = true;
		const controller = new AbortController();
		request = controller;
		const url =
			resolve('/(app)/search/all/suggestions') +
			'?' +
			new URLSearchParams({ organization: org, q: term });
		timer = setTimeout(async () => {
			try {
				const response = await fetch(url, { signal: controller.signal, redirect: 'error' });
				if (!response.ok) throw new Error('Unavailable');
				const items: DiscoveryHit[] = await response.json();
				if (!controller.signal.aborted) hits = items;
			} catch {
				if (!controller.signal.aborted) failed = true;
			} finally {
				if (!controller.signal.aborted) busy = false;
			}
		}, 240);
	}

	function shortcut(event: KeyboardEvent) {
		if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && input?.offsetWidth) {
			event.preventDefault();
			input.focus();
			input.select();
		}
	}

	function move(event: KeyboardEvent) {
		if (!text || !panel) return;
		if (event.key === 'Escape') {
			event.preventDefault();
			close();
			input.focus();
			return;
		}
		if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
		const links = [input, ...panel.querySelectorAll('a')];
		const current = links.findIndex((l) => l === event.target);
		event.preventDefault();
		links[(current + (event.key === 'ArrowDown' ? 1 : -1) + links.length) % links.length]?.focus();
	}

	const id = $props.id();
	const label = $derived(name === null ? 'Search' : `Search ${name}`);

	/** With scripts, it leads to the search's canonical address, the text trimmed or left out. */
	function tidy(event: FormDataEvent) {
		tidySearchForm(event.formData, { drafts: false });
	}
</script>

<svelte:window onkeydown={shortcut} />
<!--
	One text field opens the dedicated Search page, where scope and filters are selected. Below
	md the bottom navigation opens the same page.
-->
<form
	role="search"
	aria-label="Site search"
	method="GET"
	{action}
	onformdata={tidy}
	onfocusout={(event) => {
		if (
			!(event.relatedTarget instanceof Node) ||
			!event.currentTarget.contains(event.relatedTarget)
		)
			close();
	}}
	onsubmit={close}
	class="hidden min-w-0 flex-1 md:block md:max-w-md"
>
	<label for="{id}-q" class="sr-only">{label}</label>
	<div class="relative">
		<SearchIcon
			size={16}
			class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-app-muted"
			aria-hidden="true"
		/>
		<input
			id="{id}-q"
			bind:this={input}
			oninput={suggest}
			onkeydown={move}
			aria-controls={text ? id + '-results' : undefined}
			name="q"
			type="search"
			bind:value={entry}
			maxlength={MAX_TEXT_LENGTH}
			placeholder="{label}…"
			spellcheck="false"
			autocomplete="off"
			class="block h-9 w-full min-w-0 rounded-md border border-app-line bg-app-card pr-3 pl-9 text-sm text-app-fg placeholder:text-app-muted hover:border-app-line-strong"
		/>
		{#if text && org}
			<div
				id="{id}-results"
				bind:this={panel}
				class="absolute top-full left-0 z-50 mt-2 max-h-[65vh] w-full overflow-y-auto rounded-card border border-app-line bg-app-card p-1.5 text-sm shadow-menu"
			>
				<div class="px-3 py-2 text-xs font-medium text-app-muted" role="status">
					{busy
						? 'Searching…'
						: failed
							? 'Suggestions unavailable'
							: hits.length
								? 'Top matches'
								: 'No quick matches'}
				</div>
				{#each hits as hit (hit.kind + hit.id)}
					<a
						href={resultHref(hit, org)}
						onkeydown={move}
						class="block rounded-md px-3 py-2 text-app-fg no-underline hover:bg-app-sidebar-hover"
					>
						<span class="flex items-baseline justify-between gap-2"
							><span class="truncate font-medium">{hit.title || hit.path}</span><span
								class="text-xs text-app-muted">{hit.kind}</span
							></span
						>
						<span class="mt-0.5 block truncate font-mono text-xs text-app-muted">{hit.path}</span>
					</a>
				{/each}
				<a
					href={resolve('/(app)/search/all') +
						'?' +
						new URLSearchParams({ organization: org, q: text })}
					onkeydown={move}
					class="block border-t border-app-line px-3 py-2 font-medium">Search all object types</a
				>
			</div>
		{/if}
	</div>
</form>
