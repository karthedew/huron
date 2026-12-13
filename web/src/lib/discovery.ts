import { resolve } from '$app/paths';
import type { DiscoveryHit } from '$api/types';
import { identifierInCatalog } from '$lib/explorer';

/** Map typed search results to local routes only. */
export function resultHref(hit: DiscoveryHit, org: string) {
	const { catalog, id, path } = hit;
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
