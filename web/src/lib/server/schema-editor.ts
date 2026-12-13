import { error } from '@sveltejs/kit';
import type { SchemaEntry } from '$api/types';
import { exactJson } from '$lib/json';
import type { SchemaDraft } from '$lib/management';
import { LIST_PAGE_SIZE } from '$lib/paging';
import type { HuronApi } from './huron-api';

/** Prefill only a complete authored document. Never edit a shortened schema view. */
export async function authoredVersion(
	client: HuronApi,
	org: string,
	name: string
): Promise<SchemaDraft> {
	const latest = await client.latestSchema(org, name);
	if (!latest || latest.name !== name) error(404);
	const pretty = exactJson(latest.document, 2);
	const document = pretty.length <= 65536 ? pretty : exactJson(latest.document);
	return {
		name,
		id: latest.id,
		version: latest.version,
		parent: latest.extends_id ?? '',
		document: document.length <= 65536 ? document : null
	};
}

/** Include every independent local root. Keep existing links visible across page boundaries. */
export async function versionOptions(client: HuronApi, org: string, current: string) {
	const local = org ? await client.organizationSchemas(org, { limit: LIST_PAGE_SIZE }) : null;
	const entries = [...(local?.items ?? [])];
	let base = entries.find((entry) => entry.name === 'huron-base');
	if (!base && local?.next_cursor) {
		base = (await client.latestSchema(org, 'huron-base')) ?? undefined;
		if (base) entries.unshift(base);
	}
	const shared =
		base?.extends_id === null ? null : await client.platformSchemas({ limit: LIST_PAGE_SIZE });
	const choices = shared ? [...entries, ...shared.items] : localVersions(entries);
	if (current && !choices.some((entry) => entry.id === current)) {
		choices.unshift(await client.schema(current));
	}
	return {
		options: choices.map((entry) => ({
			id: entry.id,
			label: entry.name + ' v' + entry.version + ' · ' + entry.scope
		})),
		more: Boolean(local?.next_cursor || shared?.next_cursor)
	};
}

/** After adoption a legacy child of a shared version remains readable only. */
function localVersions(entries: SchemaEntry[]) {
	const eligible = new Set(entries.filter((e) => !e.extends_id).map((e) => e.id));
	let count;
	do {
		count = eligible.size;
		for (const entry of entries) {
			if (entry.extends_id && eligible.has(entry.extends_id)) eligible.add(entry.id);
		}
	} while (count !== eligible.size);
	return entries.filter((entry) => eligible.has(entry.id));
}
