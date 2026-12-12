<script lang="ts">
	import { resolve } from '$app/paths';
	import { Boxes, FileJson, Folder, Layers, Search } from '@lucide/svelte';
	import Pager from '$design/components/Pager.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import { displayName } from '$lib/names';
	import { resultHref } from '$lib/discovery';
	import { pageTitle } from '$lib/title';
	import { MAX_LABEL_FILTERS, MAX_TEXT_LENGTH } from '$lib/search';
	import type { PageProps } from './$types';
	let { data }: PageProps = $props();
	const types = ['catalog', 'namespace', 'collection', 'schema'];
	const problem = $derived(data.errors.q || data.errors.label || data.errors.form);
	function query(q: string, labels: string[]) {
		const params = new URLSearchParams({
			organization: data.organization ?? '',
			q,
			type: data.kind
		});
		if (data.drafts) params.set('drafts', '1');
		for (const label of labels) params.append('label', label);
		return resolve('/(app)/search/all') + '?' + params;
	}
</script>

<svelte:head><title>{pageTitle('Search all objects')}</title></svelte:head>
<div class="mx-auto max-w-5xl">
	<header class="mb-6 flex flex-wrap items-center justify-between gap-3">
		<h1>Search all objects</h1>
		<a
			class="text-sm"
			href={resolve('/(app)/search') +
				'?' +
				new URLSearchParams({ organization: data.organization ?? '', q: data.search.q })}
			>Collection search</a
		>
	</header>
	{#if !data.organization}
		<p>No organizations are available to search.</p>
	{:else}
		<form
			action={resolve('/(app)/search/all')}
			method="GET"
			role="search"
			aria-label="Find objects"
			class="space-y-4"
		>
			<div class="flex gap-2">
				<input
					class="form-control min-w-0 flex-1"
					type="search"
					name="q"
					maxlength={MAX_TEXT_LENGTH}
					value={data.search.q}
					aria-label="Words or identifier"
					placeholder="Search by name, path or keyword"
				/>
				<button class="action action-primary" type="submit"><Search size={16} />Search</button>
			</div>
			<div class="grid gap-3 text-sm sm:grid-cols-3">
				<label
					>Organization
					<select name="organization" class="form-control mt-1.5">
						{#each data.choices as org (org.id)}<option
								value={org.name}
								selected={org.name === data.organization}>{displayName(org)}</option
							>{/each}
					</select>
				</label>
				<label
					>Object type
					<select name="type" class="form-control mt-1.5">
						<option value="">All types</option>
						{#each types as kind (kind)}<option selected={data.kind === kind} value={kind}
								>{kind[0].toUpperCase() + kind.slice(1)}</option
							>{/each}
					</select>
				</label>
				<label
					>Collection label
					<input
						name="label"
						class="form-control mt-1.5"
						placeholder="key=value"
						disabled={data.labels.length >= MAX_LABEL_FILTERS}
						value={data.pendingLabel}
					/>
				</label>
			</div>
			<div class="flex flex-wrap items-center gap-2 text-sm">
				{#each data.labels as label (label)}
					<input type="hidden" name="label" value={label} />
					<a
						class="rounded-md bg-brand-soft px-2 py-1 wrap-anywhere"
						href={query(
							data.search.q,
							data.labels.filter((l) => l !== label)
						)}
						aria-label={'Remove ' + label}>{label} ×</a
					>
				{/each}
				{#if data.results?.drafts_allowed}<label class="inline-flex items-center gap-2"
						><input type="checkbox" name="drafts" value="1" checked={data.drafts} />Include drafts</label
					>{/if}
				<a
					class="ml-auto"
					href={resolve('/(app)/search/all') + '?organization=' + data.organization}
					>Clear filters</a
				>
			</div>
		</form>
		<PageExpiredNotice />
		{#if problem}
			<p role="alert" class="mt-5 rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
				{problem}
			</p>
		{:else if data.results}
			<section aria-labelledby="results" class="mt-6 border-t border-app-line">
				<div class="flex items-center justify-between gap-3 py-4">
					<h2 id="results" class="m-0 border-0 p-0 text-base">Results</h2>
					<span class="text-xs text-app-muted"
						>{data.search.q ? 'Sorted by relevance' : 'Sorted by path'}</span
					>
				</div>
				{#if !data.results.items.length}
					<p>No matching objects in this organization.</p>
					{#if data.results.suggestion}<p>
							Did you mean <a href={query(data.results.suggestion, data.labels)}
								>{data.results.suggestion}</a
							>?
						</p>{/if}
				{:else}
					<ul class="m-0 list-none divide-y divide-app-line p-0">
						{#each data.results.items as hit (hit.kind + hit.id)}
							{@const Icon =
								hit.kind === 'schema'
									? FileJson
									: hit.kind === 'namespace'
										? Folder
										: hit.kind === 'catalog'
											? Boxes
											: Layers}
							<li class="flex min-w-0 items-start gap-3 py-4">
								<Icon class="mt-1 shrink-0 text-brand" size={18} />
								<div class="min-w-0 grow">
									<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
										<a class="font-semibold wrap-anywhere" href={resultHref(hit, data.organization)}
											>{hit.title || hit.path}</a
										>
										<span class="text-xs text-app-muted capitalize"
											>{hit.kind}{hit.state ? ' · ' + hit.state : ''}</span
										>
										<span class="ml-auto text-xs text-app-muted">{hit.reason}</span>
									</div>
									<div class="mt-1 font-mono text-xs wrap-anywhere text-app-muted">{hit.path}</div>
									{#if hit.excerpt}<p class="mt-1.5 mb-0 text-sm wrap-anywhere">
											{hit.excerpt}
										</p>{/if}
								</div>
							</li>
						{/each}
					</ul>
					<Pager label="Search results" next={data.results.next_cursor} />
				{/if}
			</section>
		{/if}
	{/if}
</div>
