<script lang="ts">
	import { resolve } from '$app/paths';
	import { ChevronLeft, FileJson } from '@lucide/svelte';
	import { resultHref } from '$lib/discovery';
	import Pager from '$design/components/Pager.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import SchemaTable from '$design/components/SchemaTable.svelte';
	import { formatTimestamp, timestampAttribute } from '$lib/format';
	import { displayName } from '$lib/names';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	const source = $derived(
		data.entry.organizationId === null
			? 'Platform'
			: data.schemaOrganization === null
				? 'Organization'
				: displayName(data.schemaOrganization)
	);
	const unknownOwner = $derived(
		data.entry.organizationId !== null && data.schemaOrganization === null
	);
	const back = $derived(
		unknownOwner
			? resolve('/(app)/orgs')
			: `${resolve('/(app)/schemas')}?organization=${encodeURIComponent(data.schemaOrganization?.name ?? '')}`
	);
	const parentScope = $derived(
		data.parentSchema?.organizationId !== null &&
			data.parentSchema?.organizationId === data.entry.organizationId &&
			data.schemaOrganization !== null
			? `?organization=${encodeURIComponent(data.schemaOrganization.name)}`
			: ''
	);
	const route = $derived(resolve('/(app)/schemas/[id=uuid]', { id: data.entry.id }));
	const tabs = [
		['fields', 'Fields'],
		['changes', 'Changes'],
		['uses', 'Used by']
	] as const;
	function address(view: string, previous?: string) {
		const params = new URLSearchParams({ view });
		if (data.schemaOrganization) params.set('organization', data.schemaOrganization.name);
		if (previous) params.set('previous', previous);
		return route + '?' + params;
	}
</script>

<svelte:head
	><title>{pageTitle(`${data.entry.name} v${data.entry.version}`, 'Schemas')}</title></svelte:head
>

<a href={back} class="mb-5 inline-flex items-center gap-1 text-sm"
	><ChevronLeft size={16} aria-hidden="true" />{unknownOwner
		? 'Choose organization'
		: 'Back to schemas'}</a
>
<header class="mb-6 border-b border-app-line pb-5">
	<div class="flex min-w-0 items-start gap-2">
		<FileJson size={24} class="mt-1 shrink-0 text-app-muted" aria-hidden="true" />
		<h1 class="min-w-0 wrap-anywhere">
			{data.entry.name} <span class="text-app-muted">v{data.entry.version}</span>
		</h1>
	</div>
	<dl class="mt-4 mb-0 grid gap-4 text-sm sm:grid-cols-3">
		<div>
			<dt class="mb-1 text-xs text-app-muted">Source</dt>
			<dd class="m-0 wrap-anywhere">{source}</dd>
		</div>
		<div>
			<dt class="mb-1 text-xs text-app-muted">Extends</dt>
			<dd class="m-0 wrap-anywhere">
				{#if data.parentSchema}<a
						href={`${resolve('/(app)/schemas/[id=uuid]', { id: data.parentSchema.id })}${parentScope}`}
						>{data.parentSchema.name} v{data.parentSchema.version}</a
					>{:else}Base schema{/if}
			</dd>
		</div>
		<div>
			<dt class="mb-1 text-xs text-app-muted">Published</dt>
			<dd class="m-0 wrap-anywhere">
				<time datetime={timestampAttribute(data.entry.createdAt)}
					>{formatTimestamp(data.entry.createdAt)}</time
				><span class="mt-1 block text-xs text-app-muted">by {data.entry.createdBy}</span>
			</dd>
		</div>
	</dl>
</header>

<nav aria-label="Schema details" class="mb-5 flex flex-wrap gap-x-6 border-b border-app-line">
	{#each tabs as [key, label] (key)}
		<a
			href={address(key)}
			aria-current={data.view === key ? 'page' : undefined}
			class="border-b-2 border-transparent pb-3 text-sm font-medium text-app-muted no-underline aria-[current=page]:border-brand aria-[current=page]:text-app-fg forced-colors:aria-[current=page]:underline"
			>{label}</a
		>
	{/each}
</nav>
<PageExpiredNotice />
{#if data.view === 'uses'}
	<h2 class="m-0 border-0 p-0 text-base">Used by</h2>
	<p class="my-3 text-sm text-app-muted">
		Catalog assignments and direct collection pins for this version. Inherited use is excluded.
	</p>
	{#if data.entry.organizationId === null && data.choices.length}
		<form method="GET" action={route} class="mb-4 flex flex-wrap items-end gap-3">
			<input type="hidden" name="view" value="uses" />
			<label class="grid min-w-0 gap-1.5 text-sm"
				>Organization
				<select class="form-control" name="scope"
					>{#each data.choices as option (option.id)}
						<option value={option.name} selected={data.scope === option.name}
							>{displayName(option)}</option
						>
					{/each}</select
				>
			</label><button class="action" type="submit">Show usage</button>
		</form>
	{/if}
	{#if data.uses && data.scope}
		{#each ['catalog', 'collection'] as kind (kind)}
			{@const hits = data.uses.items.filter((h) => h.kind === kind)}
			{#if hits.length}
				<h3 class="mt-6 text-sm">
					{kind === 'catalog' ? 'Catalog assignments' : 'Collection pins'}
				</h3>
				<ul class="m-0 list-none divide-y divide-app-line p-0">
					{#each hits as hit (hit.id)}
						<li class="py-3 text-sm">
							<a class="font-mono wrap-anywhere" href={resultHref(hit, data.scope)}>{hit.path}</a>
							<span class="text-app-muted">{hit.state}</span>
						</li>
					{/each}
				</ul>
			{/if}
		{/each}
		{#if data.uses.items.length === 0}<p>No visible assignments in this organization.</p>{/if}
		<Pager label="Assignments" next={data.uses.next_cursor} />
	{:else}<p>Choose an organization in the schema registry to check assignments.</p>{/if}
{:else if data.view === 'changes' && data.changes}
	<h2 class="m-0 border-0 p-0 text-base">
		{data.changes.previous
			? 'Changes from v' + data.changes.previous + ' to v' + data.changes.current
			: 'First published version'}
	</h2>
	<p class="my-3 text-sm text-app-muted">
		Compare resolved fields and constraints, including inherited rules.
	</p>
	{#if data.entry.version > 1 || data.versions.length > 1}
		<nav aria-label="Compare with" class="mb-3 flex flex-wrap items-center gap-2 text-sm">
			Compare with
			{#each data.versions.filter((v) => v.id !== data.entry.id) as v (v.id)}
				<a
					class="action"
					href={address('changes', v.id)}
					aria-current={v.version === data.changes.previous ? 'true' : undefined}>v{v.version}</a
				>
			{/each}
		</nav>
		<Pager label="Compare versions" next={data.historyCursor} />
	{/if}
	{#each data.changes.items as item}
		<article class="border-t border-app-line py-4 text-sm">
			<h3 class="mt-0 text-sm">{item.action} <code class="wrap-anywhere">{item.path}</code></h3>
			<dl class="m-0 grid min-w-0 gap-3 md:grid-cols-2">
				{#each [['Before', item.before], ['After', item.after]] as [label, value] (label)}
					<div class="min-w-0 rounded-md bg-app-card p-3">
						<dt class="mb-1 text-xs text-app-muted">{label}</dt>
						<dd class="m-0 font-mono wrap-anywhere">{value || 'Absent'}</dd>
					</div>
				{/each}
			</dl>
		</article>
	{:else}
		<p>
			{data.changes.previous
				? 'No resolved rules changed.'
				: 'There is no earlier version of this schema.'}
		</p>
	{/each}
	{#if data.changes.truncated}<p>Showing the first 200 changes.</p>{/if}
{:else}
	<section aria-labelledby="resolved-heading">
		<h2 id="resolved-heading" class="m-0 mb-2 border-0 p-0 text-base font-semibold">
			Resolved schema
		</h2>
		<p class="mt-0 mb-4 text-sm text-app-muted">
			The metadata fields and constraints of this version, with the schemas it extends folded in.
		</p>
		<SchemaTable label="Resolved schema fields" schema={data.resolvedSchema} />
	</section>
	<details class="mt-8 border-t border-app-line pt-5">
		<summary class="w-fit cursor-pointer text-sm font-semibold">Authored schema</summary>
		<p class="mt-3 mb-4 text-sm text-app-muted">
			The document published for this version, before inheritance is applied.
		</p>
		<SchemaTable label="Authored schema fields" schema={data.authoredSchema} />
	</details>
{/if}
