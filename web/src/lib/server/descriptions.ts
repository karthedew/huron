import { error, type RequestEvent } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { MappingOut, RelationshipOut } from '$api/types';
import { capabilities } from '$lib/capabilities';
import { shortened } from '$lib/format';
import { exactJson } from '$lib/json';
import { BROWSE_PAGE_SIZE, cursorParam } from '$lib/paging';
import { schemaSummary } from '$lib/schemas';
import { ORGANIZATION_LIMIT } from '$lib/organizations';
import { match as uuid } from '../../params/uuid';
import { api, guarded } from './guard';
import { requestCookies } from './cookies';
import { isJsonObject, parseJsonExactly } from './json';
import { Invalid, reviewed, signed, saveAsset, validID } from './asset-forms';

function queryID(event: RequestEvent, key: string) {
	const value = event.url.searchParams.get(key);
	if (value !== null && !uuid(value)) error(400);
	return value;
}
function page(event: RequestEvent) {
	return { limit: BROWSE_PAGE_SIZE, cursor: cursorParam(event.url) };
}
function author<T extends { created_by: string }>(entry: T) {
	return { ...entry, created_by: shortened(entry.created_by, 1000) };
}
function showMapping({ fields, ...row }: MappingOut) {
	return { ...author(row), fields: shortened(JSON.stringify(fields, null, 2), 65536) };
}
async function source(event: RequestEvent) {
	const client = api(event);
	const { catalog, identifier } = event.params;
	if (!catalog || !identifier) error(404);
	const [record, permissions] = await Promise.all([
		client.collectionForEdit(catalog, identifier),
		client.hierarchy(catalog)
	]);
	const item = record.value;
	const schema = item.schema_id ?? item.schema.id;
	return {
		schema,
		id: item.id,
		version: item.version,
		draft: item.state === 'draft',
		admin: permissions.can_manage,
		tag: record.tag
	};
}

export async function collectionPage(event: RequestEvent) {
	const current = await guarded(event, source(event));
	const { schema, admin, draft, id, tag } = current;
	const form = admin && !draft ? signed(event, 'capture', id, tag) : null;
	const mappings = form ? await guarded(event, api(event).mappings(schema, page(event))) : null;
	return {
		current,
		capture: form,
		choices: mappings?.items.map(({ id, version }) => ({ id, version })) ?? [],
		next: mappings?.next_cursor
	};
}
export function capture(event: RequestEvent) {
	return saveAsset(event, 'capture', async (fields) => {
		const current = await guarded(event, source(event));
		if (!current.admin) error(403);
		reviewed(fields, current.id, current.tag);
		if (current.draft) error(409);
		const asset = await api(event).describeCollection(fields.id, {
			expected_version: current.version,
			mapping_id: validID(fields.mapping),
			level: fields.level
		});
		return base + '/assets/' + asset.id + '?saved=1';
	});
}

async function permissions(event: RequestEvent, id: string) {
	const client = api(event);
	const location = await client.assetLocation(id);
	const rights = await client.hierarchy(location.catalog, location.path);
	return { location, allowed: rights.can_manage };
}

function showEdge(row: RelationshipOut, id: string) {
	if (row.source_id !== id && row.target_id !== id) error(404);
	return author(row);
}
export async function assetPage(event: RequestEvent) {
	const id = event.params.id!;
	const relation = queryID(event, 'relationship');
	const client = api(event);
	const [item, { allowed, location }, edges, edge] = await guarded(
		event,
		Promise.all([
			client.asset(id),
			permissions(event, id),
			relation ? null : client.relationships(id, page(event)),
			relation ? client.relationship(relation) : null
		])
	);
	const { metadata, ...row } = item;
	const [mapping, catalog] = await guarded(
		event,
		Promise.all([client.mapping(item.mapping_id), client.catalog(location.catalog)])
	);
	if (catalog.id !== item.catalog_id) error(404);
	return {
		item: author(row),
		metadata: shortened(exactJson(metadata, 2), 100000),
		location,
		organization: catalog.organization,
		mapping: showMapping(mapping),
		relationships: edge ? [showEdge(edge, id)] : edges!.items.map((e) => showEdge(e, id)),
		selected: !!edge,
		next: edges?.next_cursor,
		assertion: allowed ? signed(event, 'relate', id, String(row.revision)) : null
	};
}

export function relate(event: RequestEvent) {
	return saveAsset(event, 'relate', async (fields) => {
		const id = event.params.id!;
		const client = api(event);
		const target = validID(fields.target);
		const { relation, evidence } = fields;
		if (
			(relation !== 'equivalent' && relation !== 'derived_from' && relation !== 'related') ||
			target === id
		)
			throw new Invalid('Choose a relationship and a different asset.');
		const [source, first, second] = await guarded(
			event,
			Promise.all([client.asset(id), permissions(event, id), permissions(event, target)])
		);
		if (!first.allowed || !second.allowed) error(403);
		reviewed(fields, id, String(source.revision));
		const edge = await client.relate({ source_id: id, target_id: target, relation, evidence });
		return event.url.pathname + '?relationship=' + edge.id + '&saved=1';
	});
}

async function series(event: RequestEvent) {
	const client = api(event);
	const id = event.params.id!;
	const [entry, account, versions] = await Promise.all([
		client.schema(id),
		client.whoami(),
		client.mappings(id, { limit: BROWSE_PAGE_SIZE })
	]);
	const permissions = capabilities(account.roles, {
		organizationId: entry.organization_id ?? undefined
	});
	const allowed = entry.organization_id
		? permissions.administerOrganization
		: permissions.platformAdmin;
	return {
		schema: schemaSummary(entry),
		versions,
		allowed,
		tag: String(versions.items[0]?.version ?? 0)
	};
}
export async function mappingPage(event: RequestEvent) {
	const { schema, versions, allowed, tag } = await guarded(event, series(event));
	const client = api(event);
	const id = queryID(event, 'mapping');
	const [selected, history, orgs] = await guarded(
		event,
		Promise.all([
			id ? client.mapping(id) : null,
			!id && cursorParam(event.url) ? client.mappings(schema.id, page(event)) : versions,
			schema.organizationId ? client.organizations({ limit: ORGANIZATION_LIMIT }) : null
		])
	);
	if (selected && selected.schema_id !== schema.id) error(404);
	return {
		schema,
		organization:
			orgs?.items.find((o) => o.id === schema.organizationId)?.name ??
			requestCookies(event).rememberedOrganization(),
		selected: selected ? showMapping(selected) : null,
		versions: history.items.map(({ fields, ...row }) => author(row)),
		next: history.next_cursor,
		latest: Number(tag),
		publish: allowed ? signed(event, 'publish', schema.id, tag) : null
	};
}
export function publish(event: RequestEvent) {
	return saveAsset(event, 'publish', async (fields) => {
		const { schema, allowed, tag } = await guarded(event, series(event));
		if (!allowed) error(403);
		reviewed(fields, schema.id, tag);
		const document = parseJsonExactly(fields.document);
		if (
			!isJsonObject(document) ||
			!Object.keys(document).length ||
			Object.values(document).some((val) => typeof val !== 'string')
		)
			throw new Invalid('Map each schema field to a concept ID in a JSON object.');
		const result = await api(event).publishMapping(schema.id, {
			expected_version: Number(fields.tag),
			fields: document as Record<string, string>
		});
		return event.url.pathname + '?mapping=' + result.id + '&saved=1';
	});
}
