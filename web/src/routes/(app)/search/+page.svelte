<script lang="ts">
	import { capabilities } from '$lib/capabilities';
	import { resolve } from '$app/paths';
	import CatalogSearch from '$design/components/CatalogSearch.svelte';
	import OrganizationSearch from '$design/components/OrganizationSearch.svelte';
	import NoOrganizations from '$design/components/NoOrganizations.svelte';
	import { DISCOVERY_KINDS } from '$api/types';
	import { formatCount } from '$lib/format';
	import { resultHref, resultLabel } from '$lib/discovery';
	import SearchForm from '$design/components/SearchForm.svelte';
	import Highlighted from '$design/components/Highlighted.svelte';
	import ObjectIcon from '$design/components/ObjectIcon.svelte';
	import Pager from '$design/components/Pager.svelte';
	import PageExpiredNotice from '$design/components/PageExpiredNotice.svelte';
	import { searchParams, type Search } from '$lib/search';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
	const labels = {
		catalog: 'Catalogs',
		namespace: 'Namespaces',
		collection: 'Collections',
		schema: 'Schemas',
		asset: 'Assets'
	};
	function href(search: Search, kind?: string) {
		const params = searchParams(search);
		if (data.ranked) {
			params.set('organization', data.ranked.scope.organization);
			params.set('type', kind ?? data.ranked.type);
			if (data.ranked.scope.catalog) params.set('catalog', data.ranked.scope.catalog);
			if (data.ranked.drafts) params.set('drafts', '1');
		}
		return resolve('/(app)/search') + '?' + params;
	}
</script>

<svelte:head><title>{pageTitle('Search')}</title></svelte:head>

<div class="mx-auto max-w-5xl">
	<h1 class="mt-0 mb-6 text-2xl font-semibold tracking-tight">Search</h1>
	{#if data.selectedOrganization === null}
		<NoOrganizations
			groups={data.user.groups}
			mode={data.authorizationMode}
			admin={capabilities(data.roles).platformAdmin}
			managed={data.managed}
		/>
	{:else}
		{#key data.search}
			{#if data.ranked}
				{@const ranked = data.ranked}
				<SearchForm
					label="Find objects"
					action={resolve('/(app)/search')}
					search={ranked.search}
					errors={ranked.errors}
					pendingLabel={ranked.pendingLabel}
					drafts={ranked.results?.drafts_allowed ?? false}
					{href}
					scope={ranked.scope}
					organizations={data.organizationList}
					type={ranked.type}
					includeDrafts={ranked.drafts}
				/>
				{#if ranked.truncated}<p class="text-sm text-app-muted">
						The menu shows the first 50 catalogs. All catalogs searches the entire organization.
					</p>{/if}
				<PageExpiredNotice />
				{#if ranked.results}<section aria-labelledby="results" class="mt-4">
						<div class="flex items-center justify-between gap-3 py-4">
							<h2 id="results" class="m-0 border-0 p-0 text-base">Results</h2>
							<span class="mr-auto text-xs text-app-muted"
								>{ranked.results.items.length}{ranked.results.next_cursor ? '+' : ''} on this page</span
							>
							<span class="text-xs text-app-muted"
								>{ranked.search.q ? 'Sorted by relevance' : 'Sorted by path'}</span
							>
						</div>
						{#if ranked.results.facets && Object.keys(ranked.results.facets).length}
							<nav aria-label="Result types" class="mb-4 flex flex-wrap gap-2 text-sm">
								{#if ranked.type !== 'all'}<a
										class="action"
										href={href({ ...ranked.search, cursor: null }, 'all')}>All types</a
									>{/if}
								{#each DISCOVERY_KINDS as kind (kind)}
									{@const count = ranked.results.facets[kind]}
									{#if count > 0}
										<a
											class={['action', kind === ranked.type && 'action-primary']}
											aria-current={ranked.type === kind ? 'true' : undefined}
											href={href({ ...ranked.search, cursor: null }, kind)}
											>{labels[kind]} <span class="tabular-nums">{formatCount(count)}</span></a
										>
									{/if}
								{/each}
							</nav>
						{/if}
						{#if !ranked.results.items.length}
							<p>No matching objects in this organization.</p>
							{#if ranked.results.suggestion}<p>
									Did you mean <a
										href={href({ ...ranked.search, q: ranked.results.suggestion, cursor: null })}
										>{ranked.results.suggestion}</a
									>?
								</p>{/if}
						{:else}
							<ul
								class="m-0 list-none divide-y divide-app-line rounded-xl border border-app-line p-1"
							>
								{#each ranked.results.items as hit (hit.kind + hit.id)}
									<li
										class="flex min-w-0 items-start gap-3 rounded-lg px-3 py-4 hover:bg-app-sidebar-hover focus-within:bg-app-sidebar-hover"
									>
										<ObjectIcon kind={hit.kind} />
										<div class="min-w-0 grow">
											<div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
												<a
													class="font-semibold wrap-anywhere"
													href={resultHref(hit, ranked.scope.organization)}
													><Highlighted text={hit.title || hit.path} q={ranked.search.q} /></a
												>
												<span
													class={[
														'min-w-0 wrap-anywhere rounded-md bg-app-sidebar px-2 py-0.5 text-xs text-app-muted',
														hit.kind !== 'asset' && 'capitalize'
													]}>{resultLabel(hit)}</span
												>
												<span class="ml-auto text-xs text-app-muted">{hit.reason}</span>
											</div>
											<div class="mt-1 font-mono text-xs wrap-anywhere text-app-muted">
												{hit.path}
											</div>
											{#if hit.excerpt}<p class="mt-1.5 mb-0 text-sm wrap-anywhere">
													{hit.excerpt}
												</p>{/if}
										</div>
									</li>
								{/each}
							</ul>
							<Pager label="Search results" next={ranked.results.next_cursor} />
						{/if}
					</section>
				{/if}
			{:else if data.catalogSearch !== null}
				<CatalogSearch
					organizations={data.organizationList}
					data={{ ...data.catalogSearch, roles: data.roles, organizations: data.organizations }}
				/>
			{:else if data.organizationSearch !== null}
				<OrganizationSearch organizations={data.organizationList} data={data.organizationSearch} />
			{/if}
		{/key}
		{#if data.moreOrganizations}<p class="mt-4 text-sm text-app-muted">
				The menu shows the first 500 organizations and your selection. <a href={resolve('/orgs')}
					>Browse all organizations</a
				>
			</p>{/if}
	{/if}
</div>
