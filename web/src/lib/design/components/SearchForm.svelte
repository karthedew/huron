<script lang="ts">
	import { CircleAlert, Search as SearchIcon, X } from '@lucide/svelte';
	import {
		MAX_TEXT_LENGTH,
		SEARCH_STATES,
		STATE_NAMES,
		formLabel,
		labelText,
		searchedStates,
		tidySearchForm,
		withoutLabel,
		type Search,
		type SearchErrors
	} from '$lib/search';
	import { REMOVE_CHIP } from '../chips';
	import { resolve } from '$app/paths';
	import { displayName } from '$lib/names';
	import type { SearchCatalogScope } from '$lib/search-links';

	interface Props {
		/** The form's name, e.g. "Catalog search". */
		label: string;
		/** The search page's own address, without a query. */
		action: string;
		search: Search;
		errors: SearchErrors;
		/** Label text that is no filter, back in the field for adding one, to be fixed there. */
		pendingLabel: string;
		/** Whether the user may see drafts here: only then can a search include them. */
		drafts: boolean;
		/** The address of this search page for another search. */
		href: (search: Search) => string;
		/** The organization and catalog choices of the central Search page. */
		scope?: SearchCatalogScope;
		organizations?: import('$lib/organizations').ShellOrganization[];
		type?: string;
		includeDrafts?: boolean;
	}

	let {
		label,
		action,
		search,
		errors,
		pendingLabel,
		drafts,
		href,
		scope,
		organizations = [],
		type,
		includeDrafts = false
	}: Props = $props();

	let org = $derived(scope?.organization);
	let kind = $derived(type ?? 'collection');
	let precise = $derived(type === undefined);
	const exact = $derived(kind === 'collection' && precise);
	const id = $props.id();
	const offered = $derived(SEARCH_STATES.filter((state) => state !== 'draft' || drafts));
	const checked = $derived(searchedStates(search));
	let draftSelected = $derived(includeDrafts || checked.includes('draft'));
	const textDescription = $derived(
		[errors.q === null ? null : `${id}-q-error`, `${id}-help`].filter((part) => part !== null)
	);

	const ERROR = 'mt-1.5 mb-0 flex items-start gap-1.5 text-sm font-semibold text-app-danger';

	/**
	 * With scripts, a search leads to its canonical address, whoever reads the form's data: the
	 * browser or SvelteKit's router. Without them, the browser's own encoding of the form reads as
	 * the same search.
	 */
	function tidy(event: FormDataEvent) {
		if (!exact) return;
		event.formData.delete('type');
		event.formData.delete('match');
		const organization = event.formData.get('organization');
		const catalog = event.formData.get('catalog');
		tidySearchForm(event.formData, { drafts });
		event.formData.delete('organization');
		event.formData.delete('catalog');
		const fields = [...event.formData];
		for (const key of new Set(event.formData.keys())) event.formData.delete(key);
		if (typeof catalog === 'string' && catalog) event.formData.set('catalog', catalog);
		else if (typeof organization === 'string' && organization)
			event.formData.set('organization', organization);
		for (const [key, value] of fields) event.formData.append(key, value);
	}
</script>

{#snippet error(message: string, field: string)}
	<p id="{id}-{field}-error" class={ERROR}>
		<CircleAlert size={16} class="mt-0.5 shrink-0" aria-hidden="true" />{message}
	</p>
{/snippet}

<!--
	Drawn afresh for each search, so its fields always hold the search shown: text typed and not
	searched is gone once another search shows, and so is a label once it became a filter.
-->
{#key search}
	<form
		role="search"
		aria-label={label}
		aria-describedby={errors.form === null ? undefined : `${id}-form-error`}
		method="GET"
		action={scope ? resolve('/(app)/search') : action}
		onformdata={tidy}
		class="space-y-3 rounded-xl border border-app-line bg-app-sidebar p-4"
	>
		{#if errors.form}{@render error(errors.form, 'form')}{/if}
		<div class="flex gap-2">
			<input
				id="{id}-q"
				name="q"
				type="search"
				aria-label="Search text"
				class="form-control min-w-0 flex-1"
				value={search.q}
				maxlength={MAX_TEXT_LENGTH}
				spellcheck="false"
				placeholder="Search by name, path or keyword"
				aria-invalid={errors.q ? 'true' : undefined}
				aria-describedby={textDescription.join(' ')}
			/>
			<button class="action action-primary" type="submit"
				><SearchIcon size={16} aria-hidden="true" />Search</button
			>
		</div>
		{#if errors.q}{@render error(errors.q, 'q')}{/if}
		<div class="grid gap-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
			{#if scope}
				<label
					>Organization
					<select class="form-control mt-1.5" name="organization" bind:value={org}>
						{#each organizations as item (item.name)}<option value={item.name}
								>{displayName(item)}</option
							>{/each}
					</select></label
				>
				<label
					>Object type
					<select class="form-control mt-1.5" name="type" bind:value={kind}>
						<option value="all">All types</option>
						<option value="catalog">Catalog</option>
						<option value="namespace">Namespace</option>
						<option value="collection">Collection</option>
						<option value="asset">Asset</option>
						<option value="schema">Schema</option>
					</select></label
				>
				<label
					>Catalog
					<select
						class="form-control mt-1.5"
						name="catalog"
						disabled={org !== scope.organization}
						value={scope.catalog ?? ''}
					>
						<option value="">All catalogs</option>
						{#each scope.catalogs as item (item.name)}<option value={item.name}
								>{displayName(item)}</option
							>{/each}
					</select></label
				>
			{/if}
			<fieldset class="m-0 min-w-0 border-0 p-0">
				<legend class="sr-only">Labels</legend>
				<label for="{id}-label">{exact ? 'Collection label' : 'Metadata label'}</label>
				<input
					id="{id}-label"
					class="form-control mt-1.5"
					aria-label="Add a label filter"
					name="label"
					type="text"
					value={pendingLabel}
					placeholder="key=value"
					spellcheck="false"
					aria-invalid={errors.label ? 'true' : undefined}
					aria-describedby={errors.label ? id + '-label-error' : undefined}
				/>
			</fieldset>
		</div>
		{#if errors.label}{@render error(errors.label, 'label')}{/if}
		{#if search.labels.length > 0}
			<ul class="m-0 mt-1.5 flex list-none flex-wrap gap-1.5 p-0" aria-label="Label filters">
				{#each search.labels as filter (labelText(filter))}
					{@const kept = formLabel(filter)}
					<li class="max-w-full">
						<input type="hidden" name={kept.name} value={kept.value} />
						<a
							href={href(withoutLabel(search, filter))}
							aria-label="Remove filter {filter.key} = {filter.value}"
							class={REMOVE_CHIP}
							><span class="min-w-0">{filter.key} = {filter.value}</span><X
								size={12}
								class="shrink-0"
								aria-hidden="true"
							/></a
						>
					</li>
				{/each}
			</ul>
		{/if}

		<div class="flex flex-wrap items-center gap-x-5 gap-y-3 text-sm">
			{#if scope && kind === 'collection'}
				<label class="inline-flex items-center gap-2"
					><input
						name="match"
						type="checkbox"
						value="exact"
						bind:checked={precise}
						class="size-4 accent-brand-strong"
					/>Exact text and state filters</label
				>
			{/if}
			{#if exact}
				<fieldset class="m-0 flex min-w-0 flex-wrap gap-x-4 gap-y-2 border-0 p-0">
					<legend class="sr-only">States</legend>
					{#each offered as state (state)}
						<label class="inline-flex items-center gap-2 text-sm">
							<input
								type="checkbox"
								name="state"
								value={state}
								checked={state === 'draft' ? draftSelected : checked.includes(state)}
								onchange={(event) => {
									if (state === 'draft') draftSelected = event.currentTarget.checked;
								}}
								class="size-4 accent-brand-strong"
							/>{STATE_NAMES[state]}
						</label>
					{/each}
				</fieldset>
			{:else if drafts && (kind === 'all' || kind === 'collection')}
				<label class="inline-flex items-center gap-2"
					><input
						name="drafts"
						type="checkbox"
						value="1"
						bind:checked={draftSelected}
						class="size-4 accent-brand-strong"
					/>Include drafts</label
				>
			{/if}
			{#if scope}<a
					class="ml-auto"
					href={resolve('/(app)/search') +
						'?' +
						new URLSearchParams({ organization: scope.organization, type: 'all', q: search.q })}
					>Clear filters</a
				>{/if}
		</div>
		<p id="{id}-help" class={exact ? 'm-0 text-xs text-app-muted' : 'sr-only'}>
			{#if exact}Search identifiers, titles and descriptions. Labels filter metadata by exact
				key=value. Results are sorted by identifier.{:else}Search for words in any order. Select
				Collection for exact text and state filters.{/if}
		</p>
	</form>
{/key}
