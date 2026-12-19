import { resolve } from '$app/paths';
import type { DiscoveryHit } from '$api/types';
import { identifierInCatalog } from '$lib/explorer';

/** Map typed search results to local routes only. */
export function resultHref(hit: DiscoveryHit, org: string) {
	const { catalog, id, path } = hit;
	if (hit.kind === 'asset') return resolve('/(app)/assets/[id=uuid]', { id });
	if (hit.kind === 'catalog')
		return resolve('/(app)/catalogs/[catalog=segment]/(overview)', { catalog });
	if (hit.kind === 'namespace')
		return resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]', {
			catalog,
			path: identifierInCatalog(path)
		});
	if (hit.kind === 'collection')
		return resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]', {
			catalog,
			identifier: identifierInCatalog(path)
		});
	return (
		resolve('/(app)/schemas/[id=uuid]', { id }) +
		(path.startsWith('platform.') ? '' : '?organization=' + encodeURIComponent(org))
	);
}

/** Distinguish a captured description from the current collection it describes. */
export function resultLabel(hit: DiscoveryHit, compact = false) {
	if (hit.kind !== 'asset') return compact || !hit.state ? hit.kind : hit.kind + ' · ' + hit.state;
	const format =
		hit.asset_kind === 'iceberg'
			? 'Iceberg'
			: hit.asset_kind === 'icechunk'
				? 'Icechunk'
				: hit.asset_kind === 'collection'
					? 'Collection asset'
					: 'Asset';
	return compact || !hit.level ? format : format + ' · ' + hit.level;
}
