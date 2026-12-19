import type {
	AssetOut,
	AssetLocationOut,
	BindingOut,
	HierarchyOut,
	JsonObject,
	MappingOut,
	MappingRef,
	NativeDetailOut,
	NativeName,
	ProvisionOut,
	RelationshipOut
} from '$api/types';
import { asOneOf, asNullable, asString, DecodeError, JsonFields, type Decoder } from './json';

export const hierarchy: Decoder<HierarchyOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		linked: f.boolean('linked'),
		native_enabled: f.boolean('native_enabled'),
		provision_enabled: f.boolean('provision_enabled'),
		can_manage: f.boolean('can_manage'),
		can_link: f.boolean('can_link'),
		can_provision: f.boolean('can_provision')
	};
};

export const binding: Decoder<BindingOut> = (value, path) => {
	const f = new JsonFields(value, path);
	const target = f.get(
		'target',
		asNullable((value, path) => {
			const t = new JsonFields(value, path);
			return {
				deployment: t.string('deployment'),
				realm: t.string('realm'),
				catalog: t.string('catalog'),
				namespace: t.strings('namespace'),
				identity: t.string('identity')
			};
		})
	);
	const state = f.get('state', asOneOf(['unlinked', 'unverified'] as const));
	if ((state === 'unlinked') !== (target === null))
		throw new DecodeError(path, 'a consistent binding');
	return {
		target,
		state,
		catalog_id: f.string('catalog_id'),
		namespace_id: f.nullableString('namespace_id'),
		parent_revision: f.nullableInteger('parent_revision'),
		revision: f.integer('revision')
	};
};

export const provision: Decoder<ProvisionOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		id: f.string('id'),
		revision: f.integer('revision'),
		kind: f.get('kind', asOneOf(['namespace', 'icechunk'] as const)),
		name: f.string('name'),
		state: f.get(
			'state',
			asOneOf(['pending', 'dispatched', 'blocked', 'applied', 'cancelled'] as const)
		),
		observed: f.get('observed', asOneOf(['unknown', 'missing', 'conflict', 'matched'] as const))
	};
};

export const nativeName: Decoder<NativeName> = (value, path) => ({
	name: new JsonFields(value, path).string('name')
});
export const nativeDetail: Decoder<NativeDetailOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		name: f.string('name'),
		table_uuid: f.nullableString('table_uuid'),
		format_version: f.nullableInteger('format_version'),
		current_schema_id: f.nullableInteger('current_schema_id'),
		last_updated_ms: f.nullableString('last_updated_ms'),
		current_snapshot_id: f.nullableString('current_snapshot_id')
	};
};

export const location: Decoder<AssetLocationOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return { catalog: f.string('catalog'), path: f.string('path') };
};
export const asset: Decoder<AssetOut & { metadata: JsonObject }> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		...author(f),
		catalog_id: f.string('catalog_id'),
		namespace_id: f.string('namespace_id'),
		kind: f.get('kind', asOneOf(['collection', 'icechunk', 'iceberg'] as const)),
		level: f.string('level'),
		reference: f.string('reference'),
		revision: f.integer('revision'),
		mapping_id: f.string('mapping_id'),
		metadata: f.object('metadata')
	};
};

export const mapping: Decoder<MappingOut> = (value, path) => {
	const f = new JsonFields(value, path);
	const fields = Object.fromEntries(
		Object.entries(f.object('fields')).map(([k, v]) => [k, asString(v, path + '.fields')])
	);
	return { ...author(f), ...mappingRef(value, path), fields };
};

export const relationship: Decoder<RelationshipOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		...author(f),
		source_id: f.string('source_id'),
		target_id: f.string('target_id'),
		source_mapping: f.get('source_mapping', mappingRef),
		target_mapping: f.get('target_mapping', mappingRef),
		relation: f.get('relation', asOneOf(['equivalent', 'derived_from', 'related'] as const)),
		evidence: f.string('evidence')
	};
};

const mappingRef: Decoder<MappingRef> = (value, path) => {
	const f = new JsonFields(value, path);
	return { id: f.string('id'), schema_id: f.string('schema_id'), version: f.integer('version') };
};
function author(f: JsonFields) {
	return {
		id: f.string('id'),
		created_at: f.string('created_at'),
		created_by: f.string('created_by')
	};
}
