<script lang="ts">
	import SchemaWorkspace from '$design/components/SchemaWorkspace.svelte';
	import { resolve } from '$app/paths';
	import { ChevronLeft, Braces, History } from '@lucide/svelte';
	import Badge from '$design/components/Badge.svelte';
	import CopyText from '$design/components/CopyText.svelte';
	import ManageLink from '$design/components/ManageLink.svelte';
	import Pager from '$design/components/Pager.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import SchemaChanges from '$design/components/SchemaChanges.svelte';
	import SchemaTable from '$design/components/SchemaTable.svelte';
	import SchemaVersionLink from '$design/components/SchemaVersionLink.svelte';
	import SectionNav from '$design/components/SectionNav.svelte';
	import { resultHref, resultLabel } from '$lib/discovery';
	import { capabilities } from '$lib/capabilities';
	import { identifierInCatalog } from '$lib/explorer';
	import { formatTimestamp, timestampAttribute } from '$lib/format';
	import { displayName } from '$lib/names';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	const source = $derived(
		data.entry.organizationId === null
			? 'Shared bases'
			: data.schemaOrganization === null
				? 'Organization'
				: displayName(data.schemaOrganization)
	);
	const unknownOwner = $derived(
		data.entry.organizationId !== null && data.schemaOrganization === null
	);
	const permissions = $derived(
		capabilities(data.roles, { organizationId: data.schemaOrganization?.id })
	);
	const canPublish = $derived(
		data.schemaOrganization
			? permissions.administerOrganization
			: !unknownOwner && permissions.platformAdmin
	);
	const usageOwner = $derived(data.choices.find((choice) => choice.name === data.scope));
	const back = $derived(
		unknownOwner
			? resolve('/(app)/orgs')
			: `${resolve('/(app)/schemas')}?organization=${encodeURIComponent(data.schemaOrganization?.name ?? '')}`
	);
	const route = $derived(resolve('/(app)/schemas/[id=uuid]', { id: data.entry.id }));
	const sections = $derived(
		[
			['fields', 'Fields'],
			['changes', 'Changes'],
			['uses', 'Used by']
		].map(([view, label]) => ({
			label,
			href: address(view),
			current: data.view === view
		}))
	);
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

<SchemaWorkspace
	owner={data.schemaOrganization}
	roles={data.roles}
	entries={data.explorerEntries}
	current={data.entry}
	next={data.explorerCursor}
	organization={data.choices.find((choice) => choice.name === data.organization) ?? data.choices[0]}
>
	<a href={back} class="mb-5 inline-flex items-center gap-1 text-sm"
		><ChevronLeft size={16} aria-hidden="true" />{unknownOwner
			? 'Choose organization'
			: 'Back to schemas'}</a
	>
	<header class="mb-6 border-b border-app-line">
		<div class="flex flex-wrap items-center justify-between gap-3">
			<div class="flex min-w-0 items-start gap-2">
				<Braces size={24} class="mt-1 shrink-0 text-brand-strong" aria-hidden="true" />
				<h1 class="min-w-0 wrap-anywhere">
					{data.entry.name} <span class="text-app-muted">v{data.entry.version}</span>
				</h1>
			</div>
			{#if canPublish}
				<ManageLink
					task="schema"
					label="New version"
					{...data.schemaOrganization ? { org: data.schemaOrganization.name } : {}}
					series={data.entry.name}
				/>
			{/if}
		</div>
		{#if !unknownOwner}
			<div class="mt-2 flex flex-wrap items-center gap-3 text-sm">
				{#if data.latestVersion?.id === data.entry.id}
					<Badge tone="accent">Latest</Badge>
				{:else if data.latestVersion}
					<a
						href={resolve('/(app)/schemas/[id=uuid]', { id: data.latestVersion.id }) +
							(data.schemaOrganization ? '?organization=' + data.schemaOrganization.name : '')}
						>Latest v{data.latestVersion.version}</a
					>
					{#if canPublish}<span class="text-app-muted"
							>New version starts from v{data.latestVersion.version}.</span
						>{/if}
				{/if}
				<a
					class="inline-flex items-center gap-1"
					href={back + '&name=' + encodeURIComponent(data.entry.name)}
					><History size={15} aria-hidden="true" />Version history</a
				>
				<a href={resolve('/(app)/schemas/[id=uuid]/mappings', { id: data.entry.id })}
					>Field mappings</a
				>
			</div>
		{/if}
		<dl class="mt-4 mb-0 grid gap-4 text-sm @md:grid-cols-2 @3xl:grid-cols-4">
			<div>
				<dt class="mb-1 text-xs text-app-muted">Source</dt>
				<dd class="m-0 wrap-anywhere">{source}</dd>
			</div>
			<div>
				<dt class="mb-1 text-xs text-app-muted">Extends</dt>
				<dd class="m-0 wrap-anywhere">
					{#if data.parentSchema}
						<SchemaVersionLink
							schema={data.parentSchema}
							organization={data.parentSchema.organizationId === data.entry.organizationId
								? data.schemaOrganization?.name
								: undefined}
						/>
					{:else}Base schema{/if}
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
			<div class="min-w-0">
				<dt class="mb-1 text-xs text-app-muted">Version ID</dt>
				<dd class="m-0"><CopyText label="version ID" value={data.entry.id} /></dd>
			</div>
		</dl>
		<SectionNav label="Schema details" {sections} />
	</header>
	<PageExpiredNotice />
	{#if data.view === 'uses'}
		<h2 class="m-0 border-0 p-0 text-base">Used by</h2>
		<p class="my-3 text-sm wrap-anywhere text-app-muted">
			These records use {data.entry.name} v{data.entry.version} directly or through a field mapping. Publishing
			a new version leaves them unchanged.
		</p>
		{#if data.entry.organizationId === null && data.choices.length}
			<form
				method="GET"
				action={route}
				data-sveltekit-keepfocus
				data-sveltekit-noscroll
				class="mb-4 flex flex-wrap items-end gap-3"
			>
				<input type="hidden" name="view" value="uses" />
				<label class="grid min-w-0 gap-1.5 text-sm"
					>Organization
					<select
						class="form-control"
						name="scope"
						onchange={(event) => event.currentTarget.form?.requestSubmit()}
						>{#each data.choices as option (option.id)}
							<option value={option.name} selected={data.scope === option.name}
								>{displayName(option)}</option
							>
						{/each}</select
					>
				</label><span class="hidden no-js:block"
					><button class="action" type="submit">Show usage</button></span
				>
			</form>
		{/if}
		{#if data.uses && data.scope}
			{#each ['catalog', 'collection', 'asset'] as kind (kind)}
				{@const hits = data.uses.items.filter((h) => h.kind === kind)}
				{#if hits.length}
					<h3 class="mt-6 text-sm">
						{kind === 'catalog'
							? 'Catalog assignments'
							: kind === 'asset'
								? 'Asset descriptions'
								: 'Collection pins'}
					</h3>
					<ul class="m-0 list-none divide-y divide-app-line p-0">
						{#each hits as hit (hit.id)}
							<li class="flex flex-wrap items-center gap-2 py-3 text-sm">
								{#if kind === 'catalog'}
									<a
										class="font-mono wrap-anywhere"
										href={resolve('/(app)/catalogs/[catalog=segment]/(overview)/schema', {
											catalog: hit.catalog
										})}>{hit.path}</a
									>
									{#if capabilities( data.roles, { organizationId: usageOwner?.id, catalogId: hit.id } ).administerCatalog}
										<ManageLink task="assign" catalog={hit.catalog} label="Change assignment" />
									{/if}
								{:else if kind === 'asset'}<a
										class="font-mono wrap-anywhere"
										href={resultHref(hit, data.scope)}>{hit.path}</a
									><span class="wrap-anywhere text-app-muted">{resultLabel(hit)}</span>{:else}<a
										class="font-mono wrap-anywhere"
										href={resolve(
											'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/schema',
											{ catalog: hit.catalog, identifier: identifierInCatalog(hit.path) }
										)}>{hit.path}</a
									>
									<span class="text-app-muted">{hit.state}</span>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
			{/each}
			{#if data.uses.items.length === 0}
				<p>No visible assignments in this organization.</p>
				{#if data.schemaOrganization && permissions.administerCatalog}
					<p class="text-sm">
						<a href={resolve('/(app)/orgs/[org=segment]', { org: data.scope })}>Choose a catalog</a> and
						open its Schema tab to preview an assignment.
					</p>
				{/if}
			{/if}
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
		<SchemaChanges comparison={data.changes} />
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
</SchemaWorkspace>
