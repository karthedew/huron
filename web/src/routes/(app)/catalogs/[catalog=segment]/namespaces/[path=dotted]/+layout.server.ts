import { loadTrail } from '$lib/server/explorer';
import { api, guarded } from '$lib/server/guard';
import type { LayoutServerLoad } from './$types';

/** The namespace and its Explorer trail shared by Overview and CLI. */
export const load = (async (event) => {
	const client = api(event);
	const { catalog, path } = event.params;
	const namespace = await guarded(event, client.namespace(catalog, path));
	const trail = await guarded(event, loadTrail(event, client, catalog, path));
	return {
		namespace,
		trail
	};
}) satisfies LayoutServerLoad;
