// Generated from docs/openapi.json by web/scripts/generate-api-types.mjs — do not edit.
// Regenerate with `npm run generate:api` after the API contract changes.

/** The authenticated shell and the first page of visible organizations. */
export interface ApplicationContext {
	organizations: Page<OrganizationOut>;
	whoami: WhoAmI;
}

/** Current local address of the original parent. */
export interface AssetLocationOut {
	catalog: string;
	path: string;
}

/** An immutable description of a collection, repository or table. */
export interface AssetOut {
	/** Format: uuid. */
	catalog_id: string;
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	/** Format: uuid. */
	id: string;
	kind: 'collection' | 'icechunk' | 'iceberg';
	level: string;
	/** Format: uuid. */
	mapping_id: string;
	metadata: Record<string, unknown>;
	/** Format: uuid. */
	namespace_id: string;
	reference: string;
	revision: number;
}

/** The registry entry to assign to a catalog. */
export interface AssignIn {
	/** Format: uuid. */
	schema_id: string;
}

/** The catalog after an assignment and the recompute counts. */
export interface AssignOut {
	assigned: CatalogOut;
	recompute: RecomputeOut;
}

/** One audit entry. */
export interface AuditOut {
	action: string;
	actor: string;
	/** Format: date-time. */
	at: string;
	catalog_id: string | null;
	detail: Record<string, unknown>;
	id: number | null;
	object_id: string | null;
	object_type: string;
	organization_id: string | null;
}

export type Backend = 'inherit' | 'filesystem' | 'polaris';

/** A selection of one deployment-approved profile for an empty organization. */
export interface BindStorage {
	/** Format: uuid. */
	organization_id: string;
	profile: string;
}

/** The local binding revision and the target that still needs verification. */
export interface BindingOut {
	/** Format: uuid. */
	catalog_id: string;
	/** Format: uuid. */
	namespace_id: string | null;
	parent_revision: number | null;
	revision: number;
	state: 'unlinked' | 'unverified';
	target: PolarisTarget | null;
}

export type BrowseKind = 'namespace' | 'iceberg' | 'icechunk';

/** Non-secret deployment features. Roles and resource policy still control each action. */
export interface CapabilitiesOut {
	authorization_mode: string;
	collection_files: boolean;
	group_assignments: boolean;
	modules: string[];
	organizations_managed: boolean;
	user_assignments: boolean;
}

/** A catalog link within the selected organization. */
export interface CatalogChoice {
	display_name: string;
	name: string;
}

/** The selected catalog, sibling choices and root folders. */
export interface CatalogExplorer {
	catalog: CatalogOut;
	choices: CatalogChoice[];
	more_catalogs: boolean;
	root: ExplorerLevel;
}

/** A new catalog. */
export interface CatalogIn {
	/** Inherit storage, require a filesystem parent or skip directories for Polaris. */
	backend?: Backend;
	description?: string;
	display_name?: string;
	name: string;
	/** Format: uuid. */
	schema_id?: string | null;
}

/** A catalog. */
export interface CatalogOut {
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	description: string;
	display_name: string;
	id: string;
	name: string;
	namespace_count: number;
	organization: string;
	schema: SchemaRefOut;
	storage?: boolean;
	version: number;
}

/** Editable text fields. Omit a field to preserve it. */
export interface CatalogPatch {
	description?: string;
	display_name?: string;
}

/** One field or document rule, with bounded values for review. */
export interface Change {
	action: string;
	after: string;
	before: string;
	path: string;
}

/** Capture metadata from the reviewed version of a settled collection. */
export interface CollectionAssetIn {
	expected_version: number;
	level: string;
	/** Format: uuid. */
	mapping_id: string;
}

/** A new draft collection. */
export interface CollectionIn {
	metadata?: Record<string, unknown> | null;
	name: string;
	/** Format: uuid. */
	schema_id?: string | null;
}

/** A collection. */
export interface CollectionOut {
	/** Format: date-time. */
	activated_at: string | null;
	catalog: string;
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	id: string;
	identifier: string;
	metadata: Record<string, unknown>;
	name: string;
	namespace: string;
	organization: string;
	problems: ProblemOut[];
	schema: SchemaRefOut;
	/** Format: uuid. */
	schema_id?: string | null;
	schema_override: Record<string, unknown> | null;
	state: string;
	storage?: string | null;
	/** Format: date-time. */
	updated_at: string;
	version: number;
}

/** Update metadata, the registry pin, or the inline override. Null clears an assignment. */
export interface CollectionPatch {
	metadata?: Record<string, unknown> | null;
	/** Format: uuid. */
	schema_id?: string | null;
	schema_override?: Record<string, unknown> | null;
}

/** Version numbers and a bounded record of changes to resolved constraints. */
export interface Comparison {
	current: number;
	items: Change[];
	previous: number | null;
	truncated?: boolean;
}

/** One ranked page and its optional spelling suggestion. */
export interface DiscoveryOut {
	drafts_allowed: boolean;
	facets?: Record<string, number> | null;
	items: MatchOut[];
	next_cursor: string | null;
	suggestion: string | null;
}

/** Groups per role on a catalog, inherited ones included. */
export interface EffectiveGroupsOut {
	catalog_admin: string[];
	contributor: string[];
	org_admin: string[];
	platform_admin: string[];
	reader: string[];
}

/** A company ID token to exchange. */
export interface ExchangeIn {
	company_token: string;
}

/** A bearer token and the identity it names. */
export interface ExchangeOut {
	/** Format: date-time. */
	expires_at: string;
	groups: string[];
	huron_token: string;
	name: string;
	subject: string;
	token_type?: string;
}

/** A namespace and whether it has visible children. */
export interface ExplorerFolder {
	empty: boolean;
	name: string;
	path: string;
}

/** One folder's children, with continuation cursors for ordinary browsing. */
export interface ExplorerLevel {
	collections: string[];
	collections_next: string | null;
	namespaces: ExplorerFolder[];
	namespaces_next: string | null;
}

/** One immediate item on the collection's read-only export. */
export interface FileOut {
	directory: boolean;
	name: string;
	readable: boolean;
	size: number;
}

/** A bounded page from a live directory. */
export interface FilesOut {
	items: FileOut[];
	next_cursor: string | null;
}

/** The result of replacing a role's groups. */
export interface GrantChangeOut {
	added: string[];
	ldap_groups: string[];
	removed: string[];
	role: string;
}

/** One group holding one role on a catalog, and the scope the grant was made at. */
export interface GrantSourceOut {
	group: string;
	role: 'platform_admin' | 'org_admin' | 'catalog_admin' | 'contributor' | 'reader';
	scope: 'platform' | 'organization' | 'catalog';
}

/** Every grant holding on a catalog, sorted by role (Platform Admin first), group, scope. */
export interface GrantSourcesOut {
	items: GrantSourceOut[];
}

/** The complete set of LDAP groups for one role. */
export interface GroupsIn {
	ldap_groups: string[];
	previous_groups?: string[] | null;
}

/** The LDAP groups holding one role. */
export interface GroupsOut {
	ldap_groups: string[];
	role: string;
}

export interface HTTPValidationError {
	detail?: ValidationError[];
}

/** Service identity, health and organization configuration mode. */
export interface Health {
	instance_id: string;
	organizations_managed: boolean;
	status: string;
	version: string;
}

/** Deployment features and caller privileges for the selected local scope. */
export interface HierarchyOut {
	can_link: boolean;
	can_manage: boolean;
	can_provision: boolean;
	linked: boolean;
	native_enabled: boolean;
	provision_enabled: boolean;
}

/** Map descriptive fields to concept IDs for one registry entry. */
export interface MappingIn {
	/** Latest mapping version. Zero starts a series. */
	expected_version?: number;
	fields: Record<string, string>;
}

/** A published field mapping. */
export interface MappingOut {
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	fields: Record<string, string>;
	/** Format: uuid. */
	id: string;
	/** Format: uuid. */
	schema_id: string;
	version: number;
}

/** The exact mapping and registry entry for a description. */
export interface MappingRef {
	/** Format: uuid. */
	id: string;
	/** Format: uuid. */
	schema_id: string;
	version: number;
}

/** A single visible search match. */
export interface MatchOut {
	asset_kind?: string | null;
	catalog: string;
	excerpt: string;
	/** Format: uuid. */
	id: string;
	kind: string;
	level?: string | null;
	path: string;
	reason: string;
	state: string;
	title: string;
}

/** Whether the namespace may hold collections. */
export interface NamespaceConfigureIn {
	collections_allowed: boolean;
}

/** A new namespace under ``parent`` (empty for the catalog root). */
export interface NamespaceIn {
	/** Inherit storage, require a filesystem parent or skip directories for Polaris. */
	backend?: Backend;
	collections_allowed?: boolean;
	name: string;
	parent?: string;
}

/** A namespace. */
export interface NamespaceOut {
	catalog: string;
	collection_count: number;
	collections_allowed: boolean;
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	id: string;
	identifier: string;
	name: string;
	namespace_count: number;
	organization: string;
	parent: string;
	path: string;
	storage?: boolean;
	version: number;
}

/** Describe an analytical asset under the reviewed namespace binding. */
export interface NativeAssetIn {
	kind: NativeKind;
	level: string;
	/** Format: uuid. */
	mapping_id: string;
	metadata: Record<string, unknown>;
	/** Format: uuid. */
	namespace_id: string;
	reference: string;
	/** Current namespace binding revision. */
	revision: number;
}

/** Reviewed native fields. Long integer identifiers use decimal strings. */
export interface NativeDetailOut {
	current_schema_id?: number | null;
	current_snapshot_id?: string | null;
	format_version?: number | null;
	last_updated_ms?: string | null;
	name: string;
	table_uuid?: string | null;
}

export type NativeKind = 'icechunk' | 'iceberg';

/** One visible direct child. */
export interface NativeName {
	name: string;
}

/** An operation reference and safe instructions for the current user. */
export interface OperationOut {
	/** Format: uuid. */
	catalog_id: string | null;
	/** Format: uuid. */
	id: string;
	kind: string;
	/** Format: uuid. */
	organization_id: string;
	path: string;
	state: string;
	writer_group: string;
}

/**
 * Groups per organization-scope role.
 * 
 * ``catalog_admin``, ``contributor`` and ``reader`` hold their role in every catalog of the
 * organization.
 */
export interface OrganizationGroupsOut {
	catalog_admin: string[];
	contributor: string[];
	org_admin: string[];
	reader: string[];
}

/** A new organization. */
export interface OrganizationIn {
	description?: string;
	display_name?: string;
	name: string;
}

/** An organization. */
export interface OrganizationOut {
	catalog_count: number;
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	/** Whether the service configuration declares it. */
	declared: boolean;
	description: string;
	display_name: string;
	id: string;
	name: string;
	version: number;
}

/** One page of a keyset-paginated list; `next_cursor` is absent or null on the last page. */
export interface Page<T> {
	items: T[];
	next_cursor?: string | null;
}

/** A native name and its expected identity in a Polaris deployment. */
export interface PolarisTarget {
	catalog: string;
	deployment: string;
	identity: string;
	/** Supply the native components in order. Use an empty array for a catalog. */
	namespace: string[];
	realm: string;
}

/** One validation problem. */
export interface ProblemOut {
	message: string;
	path: string;
	rule: string;
}

/** Request one direct child. Only the operator can specify a storage location. */
export interface ProvisionIn {
	kind: ProvisionKind;
	name: string;
}

export type ProvisionKind = 'namespace' | 'icechunk';

export type ProvisionObservation = 'unknown' | 'missing' | 'conflict' | 'matched';

/** Registration status. An engine must initialize an Icechunk repository. */
export interface ProvisionOut {
	/** Format: uuid. */
	id: string;
	kind: ProvisionKind;
	name: string;
	observed: ProvisionObservation;
	revision: number;
	state: ProvisionState;
}

export type ProvisionState = 'pending' | 'dispatched' | 'blocked' | 'applied' | 'cancelled';

/** How a schema assignment moved the catalog's collections. */
export interface RecomputeOut {
	active: number;
	changed: number;
	incomplete: number;
}

export type Relation = 'equivalent' | 'derived_from' | 'related';

/** An assertion about two local asset descriptions. */
export interface RelationshipIn {
	evidence: string;
	relation: Relation;
	/** Format: uuid. */
	source_id: string;
	/** Format: uuid. */
	target_id: string;
}

/** An assertion with its author, evidence and original mapping references. */
export interface RelationshipOut {
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	evidence: string;
	/** Format: uuid. */
	id: string;
	relation: Relation;
	/** Format: uuid. */
	source_id: string;
	source_mapping: MappingRef;
	/** Format: uuid. */
	target_id: string;
	target_mapping: MappingRef;
}

/** A fixed bundle of privileges granted to LDAP groups. */
export type Role = 'platform_admin' | 'org_admin' | 'catalog_admin' | 'contributor' | 'reader';

/** One role the caller holds. */
export interface RoleOut {
	role: string;
	scope: string;
	scope_id: string | null;
}

/** A new version of a named schema. */
export interface SchemaIn {
	document: Record<string, unknown>;
	/** Latest reviewed version. Zero starts a new series. */
	expected_version?: number;
	/** Format: uuid. */
	extends_id?: string | null;
	name: string;
}

/** A registry entry. */
export interface SchemaOut {
	/** Format: date-time. */
	created_at: string;
	created_by: string;
	document: Record<string, unknown>;
	extends_id: string | null;
	id: string;
	name: string;
	organization_id: string | null;
	scope: string;
	version: number;
}

/** Proposed rules, changes and direct references that stay on the latest version. */
export interface SchemaPreview {
	catalogs: number;
	children: number;
	comparison: Comparison;
	latest_id: string | null;
	pins: number;
	resolved: Record<string, unknown>;
}

/** A short reference to a registry entry. */
export interface SchemaRefOut {
	id: string;
	name: string;
	version: number;
}

/** A signing key without its private part. */
export interface SigningKeyOut {
	/** Format: date-time. */
	created_at: string;
	kid: string;
	public_jwk: Record<string, unknown>;
	/** Format: date-time. */
	retired_at: string | null;
}

/** The direction of both the primary field and its name tie-breaker. */
export type SortDirection = 'asc' | 'desc';

/** Recorded fields available for browsing in a consistent order. */
export type SortField = 'name' | 'created_by' | 'created_at';

/** The lifecycle state of a collection. */
export type State = 'draft' | 'active' | 'incomplete';

/** One direct user assignment and where it was granted. */
export interface UserGrantOut {
	role: string;
	scope: string;
	/** Format: uuid. */
	user_id: string;
}

export interface ValidationError {
	ctx?: Record<string, unknown>;
	input?: unknown;
	loc: (string | number)[];
	msg: string;
	type: string;
}

/** The caller, their groups and their effective roles. */
export interface WhoAmI {
	authorization_mode?: string;
	groups: string[];
	name: string;
	organizations_managed?: boolean;
	raw_profiles?: string[];
	roles: RoleOut[];
	subject: string;
	/** Format: uuid. */
	user_id?: string | null;
}
