<script lang="ts">
	import type { UserGrant } from '$api/types';
	import { isRole } from '$api/types';
	import { ROLE_NAMES } from '$lib/roles';

	let { grants }: { grants: UserGrant[] } = $props();
</script>

<h3 class="mt-6 text-sm font-semibold">Direct user grants</h3>
{#if grants.length}
	<ul class="m-0 grid list-none gap-2 p-0 text-sm" aria-label="Direct user grants">
		{#each grants as grant (`${grant.scope}:${grant.role}:${grant.user_id}`)}
			<li class="wrap-anywhere">
				<code>{grant.user_id}</code> · {isRole(grant.role) ? ROLE_NAMES[grant.role] : grant.role}
				({grant.scope})
			</li>
		{/each}
	</ul>
{:else}
	<p class="text-sm text-app-muted">No direct user grants.</p>
{/if}
