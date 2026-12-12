import { error } from '@sveltejs/kit';
import { match as isSegment } from '../../../../params/segment';
import { ORGANIZATION_LIMIT, shellOrganization } from '$lib/organizations';
import { cursorParam } from '$lib/paging';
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
	const changes =
		view === 'changes' ? await guarded(event, client.schemaChanges(entry.id, previous)) : null;
	const query = { name: entry.name, limit: 50, cursor: cursorParam(event.url) };
	const history =
		view === 'changes' && (owner || !entry.organization_id)
			? await guarded(
					event,
					owner ? client.organizationSchemas(owner.name, query) : client.platformSchemas(query)
				)
			: null;
	const uses =
		view === 'uses' && scope
			? await guarded(
					event,
					client.discover(scope, '', {
						schemaId: entry.id,
						drafts: true,
						limit: 25,
						cursor: cursorParam(event.url)
					})
				)
			: null;
	const parent =
		entry.extends_id === null ? null : await guarded(event, client.schema(entry.extends_id));
	return {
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
