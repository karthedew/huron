import { error } from '@sveltejs/kit';
import { match as isSegment } from '../../../../params/segment';
import { ORGANIZATION_LIMIT, shellOrganization } from '$lib/organizations';
import { LIST_PAGE_SIZE, SEARCH_PAGE_SIZE, cursorParam } from '$lib/paging';
import { match as uuid } from '../../../../params/uuid';
import { schemaView } from '$lib/schema-view';
import { schemaSummary } from '$lib/schemas';
import { requestCookies } from '$lib/server/cookies';
import { api, guarded } from '$lib/server/guard';
import type { PageServerLoad } from './$types';

/** A visible registered version, its authored schema and the schema with its parents composed. */
export const load = (async (event) => {
	const requested = event.url.searchParams.get('organization');
	if (requested !== null && !isSegment(requested)) {
		error(400, { message: 'Choose a valid organization.', code: 'INVALID_SEGMENT' });
	}
	const client = api(event);
	const [entry, resolved, organizations] = await guarded(
		event,
		Promise.all([
			client.schema(event.params.id, { exact: true }),
			client.resolvedSchema(event.params.id),
			client.organizations({ limit: ORGANIZATION_LIMIT })
		])
	);
	let owner = organizations.items.find(({ id }) => id === entry.organization_id);
	if (requested !== null) {
		const selected =
			organizations.items.find(({ name }) => name === requested) ??
			(await guarded(event, client.organization(requested)));
		if (selected.id !== entry.organization_id) {
			error(400, { message: 'Choose the organization that published this schema.' });
		}
		owner = selected;
	}
	const params = event.url.searchParams;
	const view = params.get('view') || 'fields';
	const previous = params.get('previous') || null;
	const requestedScope = params.get('scope');
	if (
		!['fields', 'changes', 'uses'].includes(view) ||
		(previous && !uuid(previous)) ||
		(requestedScope && !isSegment(requestedScope))
	)
		error(400);
	const current = requestCookies(event).rememberedOrganization();
	const choices = organizations.items.map(shellOrganization);
	const scope =
		entry.organization_id === null
			? requestedScope || choices.find((o) => o.name === current)?.name || choices[0]?.name || null
			: (owner?.name ?? null);
	if (scope && !choices.some((o) => o.name === scope))
		choices.push(shellOrganization(await guarded(event, client.organization(scope))));
	const cursor = cursorParam(event.url);
	const versions = (query: { name?: string; limit: number; cursor?: string | null }) =>
		owner
			? client.organizationSchemas(owner.name, query)
			: entry.organization_id === null
				? client.platformSchemas(query)
				: null;
	const [parent, registry, changes, history, uses] = await guarded(
		event,
		Promise.all([
			entry.extends_id === null ? null : client.schema(entry.extends_id),
			versions({ limit: LIST_PAGE_SIZE }),
			view === 'changes' ? client.schemaChanges(entry.id, previous) : null,
			view === 'changes' ? versions({ name: entry.name, limit: LIST_PAGE_SIZE, cursor }) : null,
			view === 'uses' && scope
				? client.discover(scope, '', {
						schemaId: entry.id,
						drafts: true,
						limit: SEARCH_PAGE_SIZE,
						cursor
					})
				: null
		])
	);
	// The registry orders each series newest first. A series can start beyond the explorer page.
	const explorerEntries = registry?.items.map(schemaSummary) ?? [];
	let latest = explorerEntries.find((item) => item.name === entry.name);
	if (!latest && registry?.next_cursor) {
		const first =
			!cursor && history
				? history.items[0]
				: await guarded(event, client.latestSchema(owner?.name ?? '', entry.name));
		if (first) {
			latest = schemaSummary(first);
			explorerEntries.push(latest);
		}
	}
	if (!explorerEntries.some((item) => item.id === entry.id))
		explorerEntries.push(schemaSummary(entry));
	return {
		latestVersion: latest ?? null,
		explorerEntries,
		explorerCursor: registry?.next_cursor ?? null,
		view,
		scope,
		choices,
		changes,
		previous,
		versions: history?.items.map(schemaSummary) ?? [],
		historyCursor: history?.next_cursor ?? null,
		uses,
		organization: owner?.name ?? requestCookies(event).rememberedOrganization(),
		schemaOrganization: owner === undefined ? null : shellOrganization(owner),
		entry: schemaSummary(entry),
		parentSchema: parent === null ? null : schemaSummary(parent),
		resolvedSchema: schemaView(resolved),
		authoredSchema: schemaView(entry.document)
	};
}) satisfies PageServerLoad;
