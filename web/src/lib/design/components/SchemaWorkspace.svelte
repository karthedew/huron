<script lang="ts">
	import { resolve } from '$app/paths';

	import {
		Braces,
		ChevronRight,
		Building2,
		Check,
		Library,
		Search,
		PanelLeft,
		ArrowRight
	} from '@lucide/svelte';
	import { capabilities } from '$lib/capabilities';
	import { displayName } from '$lib/names';
	import type { Snippet } from 'svelte';
	import type { RoleGrant } from '$api/types';
	import type { ShellOrganization } from '$lib/organizations';
	import type { SchemaSummary } from '$lib/schemas';
	import ManageLink from './ManageLink.svelte';

	interface Props {
		owner: ShellOrganization | null;
		organization?: ShellOrganization | null;
		roles: RoleGrant[];
		entries: SchemaSummary[];
		current?: SchemaSummary;
		next: string | null | undefined;
		filter?: string;
		latest?: boolean;
		children: Snippet;
	}
	let {
		owner,
		organization,
		roles,
		entries,
		current,
		next,
		filter = '',
		latest = false,
		children
	}: Props = $props();
	const platform = $derived(!owner && (!current || current.organizationId === null));
	const canAdd = $derived(
		owner && capabilities(roles, { organizationId: owner.id }).administerOrganization
	);
	const list = $derived(resolve('/(app)/schemas'));
	const scope = $derived(owner?.name ?? '');
	const params = $derived(
		new URLSearchParams({
			organization: scope,
			...(filter ? { name: filter } : {}),
			...(latest ? { latest: '1' } : {})
		})
	);
	let open = $state(false);
	let term = $derived(filter);
	const groups = $derived.by(() => {
		const names = new Map<string, SchemaSummary[]>();
		for (const entry of entries) {
			if (!entry.name.toLowerCase().includes(term.trim().toLowerCase())) continue;
			const group = names.get(entry.name) ?? [];
			group.push(entry);
			names.set(entry.name, group);
		}
		return [...names.entries()];
	});
</script>

<div class="grid items-start gap-1 bg-app-sidebar p-workspace-gap md:grid-cols-explorer">
	<aside
		aria-label="Schema explorer"
		class="min-w-0 rounded-card bg-app-card p-3 text-sm md:sticky md:top-workspace-top md:h-explorer md:max-h-explorer md:overflow-y-auto md:scrollbar-thin"
	>
		<div class="flex flex-wrap items-center justify-between gap-1">
			<button
				type="button"
				aria-expanded={open}
				aria-controls="schema-tree"
				onclick={() => (open = !open)}
				class="action no-js:hidden md:hidden"><PanelLeft size={16} />Explorer</button
			>
			<span
				class="hidden text-xs font-semibold tracking-wider text-app-muted uppercase no-js:block md:block"
				>Schema source</span
			>
			{#if owner && canAdd}<ManageLink task="schema" label="New schema" org={owner.name} />{/if}
		</div>
		<div id="schema-tree" class={['mt-3 no-js:block md:block', !open && 'hidden']}>
			{#if owner || platform}
				<nav aria-label="Schema source" class="mb-3 grid gap-1 border-b border-app-line pb-3">
					{#each [owner ?? organization, null] as source, i}
						{#if source || i === 1}
							{@const active = source ? !!owner : platform}
							<a
								href={list + '?organization=' + encodeURIComponent(source?.name ?? '')}
								aria-current={active ? 'true' : undefined}
								class="flex items-center gap-2 rounded-md px-2 py-2 text-app-fg no-underline hover:bg-app-sidebar-hover aria-[current=true]:bg-brand-soft aria-[current=true]:text-brand-strong forced-colors:aria-[current=true]:underline"
							>
								{#if source}<Building2
										size={17}
										class="shrink-0"
										aria-hidden="true"
									/>{:else}<Library size={17} class="shrink-0" aria-hidden="true" />{/if}
								<span class="min-w-0 flex-1 wrap-anywhere"
									><span class="block font-semibold"
										>{source ? displayName(source) : 'Shared bases'}</span
									>
									<span class="block text-xs text-app-muted"
										>{source ? 'Organization schemas' : 'All organizations'}</span
									></span
								>
								{#if active}<Check size={16} class="shrink-0" aria-hidden="true" />{/if}
							</a>
						{:else}<a href={resolve('/(app)/orgs')}>Browse organizations</a>{/if}
					{/each}
				</nav>
				<form
					action={list}
					method="GET"
					role="search"
					aria-label="Find a schema"
					class="mb-3 flex items-center gap-2 rounded-md border border-app-line bg-app-bg px-2 py-1.5"
				>
					<input type="hidden" name="organization" value={scope} />
					{#if latest}<input type="hidden" name="latest" value="1" />{/if}
					<Search size={15} aria-hidden="true" class="shrink-0 text-app-muted" />
					<input
						name="name"
						aria-label="Schema name"
						bind:value={term}
						type="search"
						placeholder="Filter schemas"
						maxlength="63"
						class="w-full min-w-0 text-sm"
					/>
					<button
						type="submit"
						aria-label="Find exact schema name"
						title="Find exact schema name"
						class="rounded p-1 hover:bg-app-sidebar-hover"><ArrowRight size={14} /></button
					>
				</form>
				<nav aria-label="Schema versions" class="grid min-w-0 gap-1">
					<div class="min-w-0">
						{#each groups as [name, versions] (name)}
							<details open={current?.name === name || groups.length === 1 || !!term} class="group">
								<summary
									class="flex cursor-pointer list-none items-center gap-1.5 rounded-md px-1 py-2 hover:bg-app-sidebar-hover"
								>
									<ChevronRight
										size={13}
										class="shrink-0 text-app-muted group-open:rotate-90"
										aria-hidden="true"
									/><Braces size={15} class="shrink-0 text-brand-strong" aria-hidden="true" />
									<span class="min-w-0 font-medium wrap-anywhere">{name}</span>
								</summary>
								{#each versions as item (item.id)}
									<a
										href={resolve('/(app)/schemas/[id=uuid]', { id: item.id }) +
											(owner ? '?organization=' + encodeURIComponent(scope) : '')}
										aria-label={'Open ' + item.name + ' version ' + item.version}
										aria-current={item.id === current?.id ? 'page' : undefined}
										class="ml-5 flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-app-muted no-underline hover:bg-app-sidebar-hover aria-[current=page]:bg-brand-soft aria-[current=page]:font-semibold aria-[current=page]:text-brand-strong forced-colors:aria-[current=page]:underline"
									>
										<span class="size-1.5 rounded-full border border-current"></span>Version {item.version}
									</a>
								{/each}
							</details>
						{:else}
							<p class="m-0 px-2 py-2 text-xs text-app-muted">
								{term ? 'No matches on this page.' : 'No versions here yet.'}
							</p>
						{/each}
					</div>
					{#if next}
						<a
							class="px-2 py-1.5 text-xs"
							href={list + '?' + params + '&cursor=' + encodeURIComponent(next)}>More versions</a
						>
					{/if}
				</nav>
			{:else}
				<a href={resolve('/(app)/orgs')}>Browse organizations</a>
			{/if}
		</div>
	</aside>
	<div class="@container min-h-workspace min-w-0 rounded-card bg-app-card p-4 sm:p-6">
		{@render children()}
	</div>
</div>
