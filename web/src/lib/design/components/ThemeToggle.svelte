<script lang="ts">
	import { Moon, Sun } from '@lucide/svelte';
	import { onMount } from 'svelte';

	let { settings = false }: { settings?: boolean } = $props();
	let dark = $state(false);

	onMount(() => {
		const sync = () => {
			dark = document.documentElement.classList.contains('dark');
		};
		sync();
		const observer = new MutationObserver(sync);
		observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
		return () => observer.disconnect();
	});

	function setTheme(value: boolean) {
		dark = value;
		document.documentElement.classList.toggle('dark', dark);
		const favicon = document.querySelector<HTMLLinkElement>('#huron-favicon');
		const icon = dark ? favicon?.dataset.dark : favicon?.dataset.light;
		if (favicon && icon) favicon.href = icon;
		try {
			localStorage.setItem('huron-theme', dark ? 'dark' : 'light');
		} catch {
			/* Keep the choice for this visit. */
		}
	}
</script>

{#if settings}
	<div class="flex gap-2">
		{#each [false, true] as value (value)}
			{@const Icon = value ? Moon : Sun}
			<button
				type="button"
				aria-pressed={dark === value}
				onclick={() => setTheme(value)}
				class="inline-flex items-center gap-2 rounded-lg border border-app-line px-4 py-2 text-sm font-medium hover:bg-app-sidebar-hover aria-pressed:border-brand-strong aria-pressed:bg-brand-soft aria-pressed:text-brand-strong forced-colors:aria-pressed:underline"
				><Icon size={16} aria-hidden="true" />{value ? 'Dark' : 'Light'}</button
			>
		{/each}
	</div>
{:else}
	<!--
	Without scripts it could do nothing, so it does not show. Its icon follows the page's theme
	itself, which `app.html` sets before the page draws, so it is right before the page hydrates.
-->
	<button
		type="button"
		onclick={() => setTheme(!dark)}
		class="grid size-9 shrink-0 place-items-center rounded-md border border-app-line bg-app-card text-app-muted transition hover:border-app-line-strong hover:text-app-fg no-js:hidden"
		aria-label={dark ? 'Use light mode' : 'Use dark mode'}
		title={dark ? 'Use light mode' : 'Use dark mode'}
	>
		<Moon size={17} class="dark:hidden" aria-hidden="true" /><Sun
			size={17}
			class="hidden dark:block"
			aria-hidden="true"
		/>
	</button>
{/if}
