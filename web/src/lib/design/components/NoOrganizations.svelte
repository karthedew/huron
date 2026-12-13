<script lang="ts">
	import { datalakeName } from '$lib/branding';
	import { resolve } from '$app/paths';
	import ManageLink from './ManageLink.svelte';
	import EmptyState from './EmptyState.svelte';

	interface Props {
		/** The user's groups as of sign-in. */
		groups: readonly string[];
		admin?: boolean;
		managed?: boolean;
		mode?: string;
	}

	let { groups, admin = false, managed = false, mode }: Props = $props();
</script>

{#if admin}
	<EmptyState title="Set up your first organization">
		<div class="mx-auto mt-3 max-w-lg space-y-4 text-sm">
			{#if managed}
				<p>
					Your operator manages organizations in the service configuration. Ask them to add the
					first organization.
				</p>
			{:else}
				<p>An organization groups catalogs and controls who can access them.</p>
				<ManageLink task="organization" />
			{/if}
			<p>
				Next, create a catalog and a namespace. Enable collections in that namespace to start adding
				data.
			</p>
		</div>
	</EmptyState>
{:else}
	<EmptyState title="You don't have access to any organization yet.">
		<div class="mt-3 grid gap-3 text-sm wrap-anywhere">
			{#if mode === 'internal'}
				<p class="m-0">Ask an administrator to assign a role to your account.</p>
				<a class="action mx-auto" href={resolve('/(app)/account')}>Find your account ID</a>
			{:else}
				{#if groups.length > 0}
					<p class="m-0">Your groups as of sign-in:</p>
					<ul class="m-0 flex list-none flex-wrap justify-center gap-1.5 p-0">
						{#each groups as group (group)}
							<li><code class="break-all">{group}</code></li>
						{/each}
					</ul>
				{:else}
					<p class="m-0">{datalakeName()} received no groups for your account.</p>
				{/if}
				<p class="m-0">
					Groups are read when you sign in; if you were just added to a group, sign out and sign in
					again.
				</p>
				{#if mode === 'oidc_groups'}
					<p class="m-0">Ask an administrator which company group gives you access.</p>
				{:else}
					<p class="m-0">
						To request a direct role, give your <a
							class="font-semibold underline"
							href={resolve('/(app)/account')}>account ID</a
						> to an administrator.
					</p>
				{/if}
			{/if}
			<form method="POST" action={resolve('/logout')} class="m-0">
				<button
					type="submit"
					class="h-9 rounded-md border border-app-line bg-app-card px-3 font-semibold text-app-fg hover:border-app-line-strong"
					>Sign out</button
				>
			</form>
		</div>
	</EmptyState>
{/if}
