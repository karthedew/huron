/**
 * Domain types for routes and components. Routes and components import API types only from here;
 * `openapi.ts` is generated from the contract and may change shape with it.
 */
import type {
	AuditOut,
	CatalogOut,
	CollectionOut,
	GrantSourceOut,
	NamespaceOut,
	OrganizationGroupsOut,
	OrganizationOut,
	Page as ApiPage,
	ProblemOut,
	RoleOut,
	SchemaOut,
	SchemaRefOut,
	State,
	UserGrantOut,
	WhoAmI as ApiWhoAmI
} from './openapi';

export type {
	AssetOut,
	AssetLocationOut,
	Backend,
	BindingOut,
	BrowseKind,
	CollectionAssetIn,
	HierarchyOut,
	MappingIn,
	MappingOut,
	MappingRef,
	NativeAssetIn,
	NativeDetailOut,
	NativeName,
	PolarisTarget,
	ProvisionIn,
	ProvisionOut,
	RelationshipIn,
	RelationshipOut,
	CatalogIn,
	CollectionIn,
	NamespaceIn,
	OrganizationIn,
	SchemaIn,
	RecomputeOut
} from './openapi';
export type Deployment = import('./openapi').CapabilitiesOut;
export type StorageOperation = import('./openapi').OperationOut;
export type StorageFiles = import('./openapi').FilesOut;
export type SchemaComparison = import('./openapi').Comparison;
export type SchemaPreview = Omit<import('./openapi').SchemaPreview, 'resolved'> & {
	resolved: JsonSchemaDocument;
};
export type ApplicationContext = import('./openapi').ApplicationContext;
export type CatalogExplorer = import('./openapi').CatalogExplorer;
export type ExplorerProjection = import('./openapi').ExplorerLevel;
export type Discovery = import('./openapi').DiscoveryOut;
export const DISCOVERY_KINDS = ['catalog', 'namespace', 'collection', 'asset', 'schema'] as const;
export type DiscoveryHit = import('./openapi').MatchOut;
export type Organization = OrganizationOut;
export type Catalog = CatalogOut;
export type CatalogChanges = import('./openapi').CatalogPatch;
export type CollectionChanges = import('./openapi').CollectionPatch;
export type Namespace = NamespaceOut;
export type Collection = CollectionOut;
export type CollectionState = State;
export type CollectionProblem = ProblemOut;
export type AuditEntry = AuditOut;
/** The API decoder narrows each authored schema from an arbitrary object to JSON values. */
export type SchemaEntry = Omit<SchemaOut, 'document'> & { document: JsonSchemaDocument };
export type SchemaRef = SchemaRefOut;
export type GrantSource = GrantSourceOut;
export type UserGrant = UserGrantOut;
export type OrganizationGroups = OrganizationGroupsOut;
export type WhoAmI = ApiWhoAmI;
export type RoleGrant = RoleOut;
export type Page<T> = ApiPage<T>;

/**
 * An RFC 9457 problem document, the body of every API error. It is not part of the OpenAPI
 * components, so it is written by hand from `src/huron/applications/api/problems.py`.
 */
export interface Problem {
	type: string;
	title: string;
	status: number;
	detail: string;
	code: string;
	context: Record<string, unknown>;
	instance?: string;
}

/** Any value `JSON.parse` can produce. */
export type JsonValue = null | boolean | number | string | JsonValue[] | JsonObject;

export interface JsonObject {
	[key: string]: JsonValue;
}

/** A resolved JSON Schema document as the API returns it; keywords are read by narrowing. */
export type JsonSchemaDocument = JsonObject;

export const ROLE_SCOPES = ['platform', 'organization', 'catalog'] as const;
export type RoleScope = (typeof ROLE_SCOPES)[number];

export const ROLES = [
	'platform_admin',
	'org_admin',
	'catalog_admin',
	'contributor',
	'reader'
] as const;
export type Role = (typeof ROLES)[number];

/**
 * The roles granted on an organization: `org_admin`, and the three catalog roles, which then hold
 * in every catalog of the organization (`ORGANIZATION_ROLES` of
 * `src/huron/core/security/rbac/roles.py`).
 */
export const ORGANIZATION_ROLES = ['org_admin', 'catalog_admin', 'contributor', 'reader'] as const;
export type OrganizationRole = (typeof ORGANIZATION_ROLES)[number];

/** The closed audit vocabulary of `src/huron/core/lake/audit/models.py`. */
export const AUDIT_ACTIONS = [
	'authorization.change',
	'provision.request',
	'provision.dispatch',
	'provision.cancel',
	'provision.retry',
	'provision.applied',
	'provision.blocked',
	'provision.reconcile',
	'binding.link',
	'binding.unlink',
	'storage.bind',
	'storage.prepare',
	'storage.retry',
	'files.list',
	'files.download',
	'platform.grant',
	'platform.revoke',
	'organization.create',
	'organization.update',
	'organization.delete',
	'organization.grant',
	'organization.revoke',
	'catalog.create',
	'catalog.update',
	'catalog.delete',
	'catalog.grant',
	'catalog.revoke',
	'catalog.assign_schema',
	'namespace.create',
	'namespace.delete',
	'namespace.configure',
	'mapping.publish',
	'asset.describe',
	'relationship.assert',
	'schema.publish',
	'collection.create',
	'collection.update_metadata',
	'collection.set_schema_override',
	'collection.assign_schema',
	'collection.activate',
	'collection.mark_incomplete',
	'collection.mark_active',
	'collection.commit',
	'collection.delete',
	'signing_key.rotate'
] as const;
export type AuditAction = (typeof AUDIT_ACTIONS)[number];

export function isRole(value: string): value is Role {
	return ROLES.some((role) => role === value);
}

export function isAuditAction(value: string): value is AuditAction {
	return AUDIT_ACTIONS.some((action) => action === value);
}
