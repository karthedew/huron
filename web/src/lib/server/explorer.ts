import type { ExplorerProjection } from '$api/types';
import { explorerLevel, pathPrefixes, type ExplorerLevel, type TrailLevel } from '../explorer';
import { LIST_PAGE_SIZE } from '../paging';
import { fanOut } from './fan-out';
import { degrade, type GuardEvent } from './guard';
import type { HuronApi } from './huron-api';

/**
 * How many levels of a trail load at once; each asks for one compact projection. A path may have over a
 * hundred levels (identifiers hold up to 255 bytes), and every reader of a page below it would
 * otherwise send all their requests to the API at the same instant.
 */
export const TRAIL_CONCURRENCY = 4;

// The page's own namespace lists 50 collections. Ancestors show ten before the More link.
export const ANCESTOR_COLLECTIONS = 10;

/** Expand the allowed collection names into local identifiers without reading their metadata. */
export function projectedLevel(
	catalog: string,
	parent: string,
	level: ExplorerProjection
): ExplorerLevel {
	return {
		parent,
		namespaces: level.namespaces,
		namespacesNext: level.namespaces_next,
		collections: level.collections.map((name) => ({
			name,
			identifier: catalog + '.' + parent + '.' + name
		})),
		collectionsNext: level.collections_next
	};
}

/** The tree fetch needs only the root namespaces or one compact folder. */
export async function loadLevel(
	client: HuronApi,
	catalog: string,
	parent: string,
	collections = LIST_PAGE_SIZE
): Promise<ExplorerLevel> {
	if (!parent)
		return explorerLevel('', await client.namespaces(catalog, '', { limit: LIST_PAGE_SIZE }), null);
	return projectedLevel(catalog, parent, await client.explorerLevel(catalog, parent, collections));
}

/**
 * The levels on the way to a namespace below the root, the namespace's own included
 * (`deep.a` gives the levels of `deep` and `deep.a`), `TRAIL_CONCURRENCY` at a time; those
 * above the namespace list `ANCESTOR_COLLECTIONS` collections. A level whose read fails is a
 * failed level, which the explorer offers to load again, so one namespace that cannot be read
 * fails no page below it; the failure is logged, and an expired Huron token still ends the
 * session.
 */
export async function loadTrail(
	event: GuardEvent,
	client: HuronApi,
	catalog: string,
	path: string
): Promise<TrailLevel[]> {
	const prefixes = pathPrefixes(path);
	const own = prefixes.length - 1;
	// No deadline of its own: each read has the API's timeout.
	const settlements = await fanOut(
		prefixes.map((prefix, index) => ({
			prefix,
			collections: index === own ? LIST_PAGE_SIZE : ANCESTOR_COLLECTIONS
		})),
		({ prefix, collections }) => loadLevel(client, catalog, prefix, collections),
		{ concurrency: TRAIL_CONCURRENCY, signal: new AbortController().signal }
	);
	return settlements.map((settlement, index): TrailLevel => {
		if (settlement.status === 'answered') return settlement.value;
		if (settlement.status === 'failed') degrade(event, settlement.failure);
		return { parent: prefixes[index], failed: true };
	});
}
