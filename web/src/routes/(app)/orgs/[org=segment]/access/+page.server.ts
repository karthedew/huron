import { api, guarded } from '$lib/server/guard';
import type { PageServerLoad } from './$types';

/** Require organization read access before requesting the individual account grants. */
export const load = (async (event) => {
	const client = api(event);
	const groups = await guarded(event, client.organizationGrants(event.params.org));
	const users = await guarded(event, client.userGrants('organizations', event.params.org));
	return { groups, users };
}) satisfies PageServerLoad;
