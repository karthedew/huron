<script lang="ts">
	import ManageLink from '$design/components/ManageLink.svelte';
	import { capabilities } from '$lib/capabilities';
	import { grantOptions, roleLabels } from '$lib/management';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const grants = $derived(
		grantOptions(capabilities(data.roles), data.authorizationMode, 'platform')
	);
	const recipient = $derived(
		grants.sources.length === 2
			? 'a Huron account or group'
			: grants.sources.includes('user')
				? 'a Huron account'
				: 'a group'
	);
</script>

<svelte:head><title>{pageTitle('Admin settings')}</title></svelte:head>

<div class="mx-auto max-w-5xl">
	<h1 class="m-0 border-b border-app-line pb-5 text-2xl">Admin settings</h1>
	{#if grants.roles.length}
		<section class="@container pt-5" aria-labelledby="administrators">
			<div
				class="flex flex-col items-start gap-3 @lg:flex-row @lg:items-center @lg:justify-between @lg:gap-6"
			>
				<div class="min-w-0">
					<h2 id="administrators" class="m-0 border-0 p-0 text-base font-semibold">
						Platform administrators
					</h2>
					<p class="mt-1 mb-0 text-sm text-app-muted">
						Grant or revoke the {roleLabels.platform_admin} role for {recipient}. This role applies
						to every organization.
					</p>
				</div>
				<div class="shrink-0"><ManageLink task="access" label="Platform access" /></div>
			</div>
		</section>
	{:else}
		<p class="mt-5 text-sm text-app-muted">Platform access is unavailable.</p>
	{/if}
</div>
