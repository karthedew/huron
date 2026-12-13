import { catalogAccess } from '$lib/access';
import { api, fail } from '$lib/server/guard';
import { HuronApiError } from '$lib/server/huron-api';
import type { PageServerLoad } from './$types';

/**
 * The groups holding each role on the catalog, by where each was granted: the platform, the
 * catalog's organization (whose grants hold in all its catalogs) or the catalog itself. The API
 * lets every role that can see a catalog read them (`CATALOG_READ`); should it refuse, the tab
 * says so and the rest of the catalog's page stays.
 */
export const load = (async (event) => {
	try {
		const client = api(event);
		const access = catalogAccess(await client.catalogGrantSources(event.params.catalog));
		return { access, users: await client.userGrants('catalogs', event.params.catalog) };
	} catch (failure) {
		if (failure instanceof HuronApiError && failure.status === 403)
			return { access: null, users: [] };
		fail(event, failure);
	}
}) satisfies PageServerLoad;
