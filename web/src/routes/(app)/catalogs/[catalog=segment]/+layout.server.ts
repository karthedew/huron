import { projectedLevel } from '$lib/server/explorer';
import { api, guarded } from '$lib/server/guard';
import type { LayoutServerLoad } from './$types';

/** The catalog, sibling choices and visible root folders share one authenticated read. */
export const load = (async (event) => {
	const { catalog, choices, more_catalogs, root } = await guarded(
		event,
		api(event).catalogExplorer(event.params.catalog)
	);
	return {
		organization: catalog.organization,
		catalog,
		catalogs: choices,
		moreCatalogs: more_catalogs,
		root: projectedLevel(catalog.name, '', root)
	};
}) satisfies LayoutServerLoad;
