import { error } from '@sveltejs/kit';
import { capabilities } from '$lib/capabilities';
import { requestCookies } from '$lib/server/cookies';
import { api, guarded } from '$lib/server/guard';
import type { PageServerLoad } from './$types';

/** Check the current user's platform role even on a direct visit to Admin settings. */
export const load = (async (event) => {
	const account = await guarded(event, api(event).whoami());
	if (!capabilities(account.roles).platformAdmin) error(403);
	return { organization: requestCookies(event).rememberedOrganization() };
}) satisfies PageServerLoad;
