<script lang="ts">
	import { page } from '$app/state';
	import type { Organization, RoleGrant } from '$api/types';
	import { capabilities } from '$lib/capabilities';
	import { pageTitle } from '$lib/title';
	import ManageLink from './ManageLink.svelte';
	import NoOrganizations from './NoOrganizations.svelte';
	import OrganizationCard from './OrganizationCard.svelte';
	import PageExpiredNotice from './PageExpiredNotice.svelte';
	import Pager from './Pager.svelte';

	interface Props {
		title: string;
		description?: string;
		data: {
			organizationList: readonly Organization[];
			roles: readonly RoleGrant[];
			user: { groups: readonly string[] };
			authorizationMode?: string;
			managed?: boolean;
		};
		pagination?: { next: string | null };
	}

	let { title, description, data, pagination }: Props = $props();
	const admin = $derived(capabilities(data.roles).platformAdmin);
	const emptyFirstPage = $derived(
		!data.organizationList.length && (!pagination || !page.url.searchParams.get('cursor'))
	);
</script>

<svelte:head><title>{pageTitle(title)}</title></svelte:head>

<div class="flex flex-wrap items-center justify-between gap-4">
	<div class="min-w-0 grow">
		<h1>{title}</h1>
		{#if description}
			<p class="mt-2 text-sm text-app-muted">{description}</p>
		{/if}
	</div>
	{#if admin && !data.managed && !emptyFirstPage}
		<ManageLink task="organization" />
	{/if}
</div>
{#if pagination}<PageExpiredNotice />{/if}
{#if data.organizationList.length}
	<ul class="mt-6 grid list-none gap-3 p-0 sm:grid-cols-2 xl:grid-cols-3">
		{#each data.organizationList as organization (organization.id)}
			<li class="grid min-w-0"><OrganizationCard {organization} /></li>
		{/each}
	</ul>
{:else if emptyFirstPage}
	<div class="mt-6">
		<NoOrganizations
			groups={data.user.groups}
			mode={data.authorizationMode}
			{admin}
			managed={data.managed}
		/>
	</div>
{:else}
	<p class="mt-6 text-app-muted">No organizations on this page.</p>
{/if}
{#if pagination}
	<Pager label="Organization pages" next={pagination.next} />
{/if}
