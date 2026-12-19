import * as assets from './asset-api';
import type { ExchangeOut } from '$api/openapi';
import { ORGANIZATION_LIMIT } from '$lib/organizations';
import { exactJson } from '$lib/json';
import type { BrowseSort } from '$lib/browse-sort';
import { DISCOVERY_KINDS, ROLES, ROLE_SCOPES } from '$api/types';
import type {
	BrowseKind,
	CollectionAssetIn,
	MappingIn,
	NativeAssetIn,
	PolarisTarget,
	ProvisionIn,
	RelationshipIn,
	ApplicationContext,
	CatalogExplorer,
	ExplorerProjection,
	AuditEntry,
	Discovery,
	DiscoveryHit,
	Deployment,
	CatalogIn,
	CollectionIn,
	NamespaceIn,
	OrganizationIn,
	SchemaIn,
	SchemaComparison,
	SchemaPreview,
	StorageOperation,
	StorageFiles,
	RecomputeOut,
	Role,
	Catalog,
	CatalogChanges,
	CollectionChanges,
	Collection,
	CollectionProblem,
	GrantSource,
	JsonSchemaDocument,
	JsonValue,
	Namespace,
	Organization,
	OrganizationGroups,
	Page,
	RoleGrant,
	SchemaEntry,
	SchemaRef,
	UserGrant,
	WhoAmI
} from '$api/types';
import {
	DecodeError,
	JsonFields,
	asArray,
	asNullable,
	asObject,
	asOneOf,
	isJsonObject,
	parseJson,
	parseJsonExactly,
	type Decoder
} from './json';

interface ReadAnswer {
	body: JsonValue;
	tag: string | null;
}

interface SchemaQuery extends PageRequest {
	name?: string;
	latest?: boolean;
}

export interface PageRequest {
	cursor?: string | null;
	limit?: number;
}

/** Pagination and optional global sort for catalogs, namespaces and collections. */
export interface BrowseQuery extends PageRequest, Partial<BrowseSort> {}

export interface CatalogQuery extends BrowseQuery {
	organization?: string;
}

export interface SearchQuery extends PageRequest {
	q?: string;
	/** `key=value` filters; each becomes one `label` parameter. */
	labels?: readonly string[];
	states?: readonly string[];
}

/** What a caller may add to a request. */
export interface RequestOptions {
	/**
	 * Aborts the request, on top of the client's timeout; an aborted request fails as the API
	 * being unreachable. A request with a signal is never shared with other callers (see
	 * `memoize`), whom aborting it would fail too.
	 */
	signal?: AbortSignal;
	/**
	 * Keep the digits of integers past 2^53 (`parseJsonExactly`), for an answer whose digits a
	 * page shows. Shared only with other exact reads of the same address.
	 */
	exact?: boolean;
}

export interface HuronApiErrorInit {
	status: number;
	code: string;
	title: string;
	detail?: string;
	context?: Record<string, unknown>;
	requestId?: string;
}

/**
 * A failed API call. `detail` and `context` are the API's own free text: never show or log
 * them; `requestId` finds the API's own log entry. Network failures and timeouts are
 * `503 API_UNREACHABLE`; answers that are not problem documents have the code `HTTP`.
 */
export class HuronApiError extends Error {
	readonly status: number;
	readonly code: string;
	readonly title: string;
	readonly detail: string;
	readonly context: Record<string, unknown>;
	readonly requestId?: string;

	constructor({ status, code, title, detail = '', context = {}, requestId }: HuronApiErrorInit) {
		super(`Huron API answered ${status} ${code}`);
		this.name = 'HuronApiError';
		this.status = status;
		this.code = code;
		this.title = title;
		this.detail = detail;
		this.context = context;
		if (requestId !== undefined) this.requestId = requestId;
	}
}

export interface HuronApiOptions {
	traceparent?: string | null;
	/** The API origin; `/api/v1` is appended. */
	baseUrl: string;
	token: string;
	fetch?: typeof fetch;
	timeoutMs: number;
	/** Share GET answers by URL; for clients that live for one request. */
	memoize?: boolean;
	/** The most bytes of one answer it reads; `MAX_ANSWER_BYTES` unless a test sets fewer. */
	maxAnswerBytes?: number;
}

/**
 * The most bytes the web reads of one API answer; a longer one fails as a `502` without being
 * read further. Lists carry each collection whole, metadata of up to a mebibyte and a schema
 * override the API puts no limit on, so one answer could otherwise fill the web's single
 * process, whose memory also holds every user's session. 64 MiB is well above any first page of
 * 50 collections whose metadata keeps to the API's limit.
 */
export const MAX_ANSWER_BYTES = 64 * 1024 * 1024;

/**
 * The Huron API, called with the signed-in user's Huron token.
 *
 * The token sits in a private field, so an instance can never be serialized into page data.
 * Requests use the global fetch without cookies: SvelteKit's `event.fetch` would forward the
 * browser's cookies to same-site hosts.
 */
export class HuronApi {
	#context?: Promise<ApplicationContext>;
	readonly #baseUrl: string;
	readonly #token: string;
	readonly #trace: Record<string, string>;
	readonly #fetch: typeof fetch;
	readonly #timeoutMs: number;
	readonly #maxAnswerBytes: number;
	readonly #json: Map<string, Promise<ReadAnswer>> | undefined;
	readonly #text: Map<string, Promise<string>> | undefined;

	constructor({
		baseUrl,
		token,
		traceparent,
		fetch = globalThis.fetch,
		timeoutMs,
		memoize = false,
		maxAnswerBytes = MAX_ANSWER_BYTES
	}: HuronApiOptions) {
		this.#baseUrl = baseUrl;
		this.#token = token;
		this.#trace = traceHeaders(traceparent);
		this.#fetch = fetch;
		this.#timeoutMs = timeoutMs;
		this.#maxAnswerBytes = maxAnswerBytes;
		this.#json = memoize ? new Map() : undefined;
		this.#text = memoize ? new Map() : undefined;
	}

	deployment(): Promise<Deployment> {
		return this.#get(['capabilities'], [], deployment);
	}

	/** The app layout shares its one request with matching reads from child loads. */
	useContext(): void {
		if (this.#json) this.#context ??= this.#get(['context'], [], applicationContext);
	}

	whoami(): Promise<WhoAmI> {
		if (this.#context) return this.#context.then((context) => context.whoami);
		return this.#get(['auth', 'whoami'], [], whoAmI);
	}

	organizations(page: PageRequest = {}): Promise<Page<Organization>> {
		if (this.#context && !page.cursor && page.limit === ORGANIZATION_LIMIT) {
			return this.#context.then((context) => context.organizations);
		}
		return this.#get(['organizations'], pageQuery(page), pageOf(organization));
	}

	async organization(name: string): Promise<Organization> {
		if (this.#context) {
			const listed = (await this.#context).organizations.items.find((item) => item.name === name);
			if (listed) return listed;
		}
		return this.#get(['organizations', name], [], organization);
	}

	/**
	 * The groups granted each role on the organization itself: `org_admin`, and the catalog roles
	 * that hold in every catalog of it. The API answers 403 to a caller without a role at the
	 * organization (one who holds roles on single catalogs only).
	 */
	organizationGrants(name: string): Promise<OrganizationGroups> {
		return this.#get(['organizations', name, 'grants'], [], organizationGroups);
	}

	userGrants(resource: 'organizations' | 'catalogs', name: string): Promise<UserGrant[]> {
		return this.#get([resource, name, 'user-grants'], [], asArray(userGrant));
	}

	catalogs({ organization: owner, ...page }: CatalogQuery = {}): Promise<Page<Catalog>> {
		const query: Query = owner === undefined ? [] : [['organization', owner]];
		return this.#get(['catalogs'], [...query, ...browseQuery(page)], pageOf(catalog));
	}

	catalogExplorer(name: string): Promise<CatalogExplorer> {
		return this.#get(['catalogs', name, 'explorer'], [], catalogExplorer);
	}

	explorerLevel(name: string, parent: string, limit: number): Promise<ExplorerProjection> {
		return this.#get(
			['catalogs', name, 'explorer', parent],
			[['limit', String(limit)]],
			explorerProjection
		);
	}

	catalog(name: string): Promise<Catalog> {
		return this.#get(['catalogs', name], [], catalog);
	}

	/** The catalog's resolved schema, its integers past 2^53 with their digits (`exact`). */
	catalogSchema(name: string): Promise<JsonSchemaDocument> {
		return this.#get(['catalogs', name, 'schema'], [], schemaDocument, { exact: true });
	}

	/**
	 * Every group holding a role on the catalog, once per scope it was granted at: the platform,
	 * the catalog's organization (inherited by all its catalogs) or the catalog itself. Sorted by
	 * role (Platform Admin first), then group, then scope.
	 */
	catalogGrantSources(name: string): Promise<GrantSource[]> {
		return this.#get(['catalogs', name, 'grants', 'sources'], [], grantSources);
	}

	catalogLog(name: string, page: PageRequest = {}): Promise<Page<AuditEntry>> {
		return this.#get(['catalogs', name, 'log'], pageQuery(page), pageOf(auditEntry));
	}

	/** Direct children of `parent` (a dotted path; empty for the catalog root). */
	namespaces(
		catalogName: string,
		parent: string,
		page: BrowseQuery = {}
	): Promise<Page<Namespace>> {
		const query: Query = parent === '' ? [] : [['parent', parent]];
		return this.#get(
			['catalogs', catalogName, 'namespaces'],
			[...query, ...browseQuery(page)],
			pageOf(namespace)
		);
	}

	namespace(catalogName: string, path: string): Promise<Namespace> {
		return this.#get(['catalogs', catalogName, 'namespaces', path], [], namespace);
	}

	namespaceCollections(
		catalogName: string,
		path: string,
		page: BrowseQuery = {}
	): Promise<Page<Collection>> {
		return this.#get(
			['catalogs', catalogName, 'namespaces', path, 'collections'],
			browseQuery(page),
			pageOf(collection)
		);
	}

	/** A collection by its identifier without the catalog (`namespace.path.name`). */
	collectionByIdentifier(
		catalogName: string,
		rest: string,
		options: RequestOptions = {}
	): Promise<Collection> {
		return this.#get(['catalogs', catalogName, 'collections', rest], [], collection, options);
	}

	collection(id: string, options: RequestOptions = {}): Promise<Collection> {
		return this.#get(['collections', id], [], collection, options);
	}

	/** The collection's resolved schema, its integers past 2^53 with their digits (`exact`). */
	collectionSchema(id: string): Promise<JsonSchemaDocument> {
		return this.#get(['collections', id, 'schema'], [], schemaDocument, { exact: true });
	}

	/** The canonical `metadata.json` text, byte for byte. */
	async collectionSidecar(id: string): Promise<string> {
		const url = this.#url(['collections', id, 'metadata.json'], []);
		return this.#memo(this.#text, url.href, () =>
			request(this.#fetch, url, this.#init('GET'), this.#timeoutMs, true).then((response) =>
				readText(response, this.#maxAnswerBytes)
			)
		);
	}

	collectionLog(id: string, page: PageRequest = {}): Promise<Page<AuditEntry>> {
		return this.#get(['collections', id, 'log'], pageQuery(page), pageOf(auditEntry));
	}

	search(
		catalogName: string,
		{ q, labels = [], states = [], ...page }: SearchQuery = {},
		options: RequestOptions = {}
	): Promise<Page<Collection>> {
		const query: Query = [
			...(q === undefined || q === '' ? [] : [['q', q] as const]),
			...labels.map((label) => ['label', label] as const),
			...states.map((state) => ['state', state] as const),
			...pageQuery(page)
		];
		return this.#get(['catalogs', catalogName, 'search'], query, pageOf(collection), options);
	}

	/** Toolbar suggestions use their own bounded operation without shared cancellation. */
	suggestions(org: string, q: string, signal: AbortSignal): Promise<Discovery> {
		return this.#get(
			['search', 'suggestions'],
			[
				['org', org],
				['q', q],
				['limit', '5']
			],
			discovery,
			{ signal }
		);
	}

	discover(
		org: string,
		q: string,
		{
			kind = '',
			catalog = '',
			drafts = false,
			facets = false,
			schemaId = '',
			labels = [],
			...page
		}: PageRequest & {
			kind?: string;
			catalog?: string;
			schemaId?: string;
			facets?: boolean;
			drafts?: boolean;
			labels?: string[];
		} = {},
		options: RequestOptions = {}
	): Promise<Discovery> {
		const query: [string, string][] = [
			['org', org],
			['q', q]
		];
		if (schemaId) query.push(['schema_id', schemaId]);
		if (kind) query.push(['type', kind]);
		if (catalog) query.push(['catalog', catalog]);
		if (drafts) query.push(['drafts', 'true']);
		for (const label of labels) query.push(['label', label]);
		if (facets) query.push(['facets', 'true']);
		return this.#get(['search'], [...query, ...pageQuery(page)], discovery, options);
	}

	/** Registered versions owned by an organization, ordered by name then newest version. */
	organizationSchemas(name: string, page: SchemaQuery = {}): Promise<Page<SchemaEntry>> {
		return this.#get(['organizations', name, 'schemas'], schemaQuery(page), pageOf(schemaEntry));
	}

	/** Platform schema versions available to every signed-in user. */
	platformSchemas(page: SchemaQuery = {}): Promise<Page<SchemaEntry>> {
		return this.#get(['platform', 'schemas'], schemaQuery(page), pageOf(schemaEntry));
	}

	/** Read the latest authored version for editing, with the original integer digits. */
	async latestSchema(org: string, name: string): Promise<SchemaEntry | null> {
		const page = await this.#get(
			schemaRegistry(org),
			schemaQuery({ name, latest: true, limit: 1 }),
			pageOf(schemaEntry),
			{ exact: true }
		);
		return page.items[0] ?? null;
	}

	/** A visible registry entry; exact reads keep the authored document's integer digits. */
	schema(id: string, options: RequestOptions = {}): Promise<SchemaEntry> {
		return this.#get(['schemas', id], [], schemaEntry, options);
	}

	/** A visible registry version with its parents composed, keeping every integer digit. */
	resolvedSchema(id: string): Promise<JsonSchemaDocument> {
		return this.#get(['schemas', id, 'resolved'], [], schemaDocument, { exact: true });
	}

	/** Load the edit revision together with the values that produced it. */
	catalogForEdit(name: string) {
		return this.#versioned(['catalogs', name], catalog);
	}

	collectionForEdit(name: string, identifier: string) {
		return this.#versioned(['catalogs', name, 'collections', identifier], collection);
	}

	updateCatalog(name: string, tag: string, changes: CatalogChanges) {
		return this.#write('PATCH', ['catalogs', name], changes, catalog, tag);
	}

	updateCollection(id: string, tag: string, changes: CollectionChanges) {
		return this.#write('PATCH', ['collections', id], changes, collection, tag);
	}

	organizationForEdit(name: string) {
		return this.#versioned(['organizations', name], organization);
	}

	namespaceForEdit(name: string, path: string) {
		return this.#versioned(['catalogs', name, 'namespaces', path], namespace);
	}

	updateOrganization(name: string, tag: string, changes: CatalogChanges) {
		return this.#write('PATCH', ['organizations', name], changes, organization, tag);
	}

	createOrganization(body: OrganizationIn) {
		return this.#write('POST', ['organizations'], body, organization);
	}

	createCatalog(org: string, body: CatalogIn) {
		return this.#write('POST', ['organizations', org, 'catalogs'], body, catalog);
	}

	createNamespace(name: string, body: NamespaceIn) {
		return this.#write('POST', ['catalogs', name, 'namespaces'], body, namespace);
	}

	configureNamespace(name: string, path: string, tag: string, allowed: boolean) {
		return this.#write(
			'PATCH',
			['catalogs', name, 'namespaces', path],
			{ collections_allowed: allowed },
			namespace,
			tag
		);
	}

	createCollection(name: string, path: string, body: CollectionIn) {
		return this.#write(
			'POST',
			['catalogs', name, 'namespaces', path, 'collections'],
			body,
			collection
		);
	}

	activateCollection(id: string, tag: string) {
		return this.#write('POST', ['collections', id, 'activate'], undefined, collection, tag);
	}

	schemaChanges(id: string, previous: string | null) {
		return this.#get(
			['schemas', id, 'changes'],
			previous ? [['previous', previous]] : [],
			comparison
		);
	}

	/** Resolve a document without comparing or publishing it. */
	validateSchema(org: string, body: SchemaIn) {
		return this.#write(
			'POST',
			[...schemaRegistry(org), 'validate'],
			body,
			schemaDocument,
			undefined,
			[],
			true
		);
	}

	/** Check a proposed version and compare it to the reviewed series without publishing. */
	previewSchema(org: string, body: SchemaIn) {
		return this.#write(
			'POST',
			[...schemaRegistry(org), 'preview'],
			body,
			schemaPreview,
			undefined,
			[],
			true
		);
	}

	/** Publish only against the reviewed version of the named series. */
	publishSchema(org: string, body: SchemaIn) {
		return this.#write('POST', schemaRegistry(org), body, schemaEntry);
	}

	assignSchema(name: string, schema_id: string, tag: string, preview: boolean) {
		return this.#write(
			'PUT',
			['catalogs', name, 'schema'],
			{ schema_id },
			assignment,
			tag,
			preview ? [['preview', 'true']] : []
		);
	}

	platformGroups() {
		return this.#get(['platform', 'grants'], [], (value, path) =>
			new JsonFields(value, path).strings('ldap_groups')
		);
	}

	changeGroups(scope: GrantTarget, role: Role, groups: string[], previous: string[]) {
		return this.#write(
			'PUT',
			[...scope, 'grants', role],
			{ ldap_groups: groups, previous_groups: previous },
			(value, path) => new JsonFields(value, path).strings('ldap_groups')
		);
	}

	changeUser(scope: GrantTarget, role: Role, id: string, add: boolean) {
		return this.#write(
			add ? 'PUT' : 'DELETE',
			[...scope, 'user-grants', role, id],
			undefined,
			(value, path) => {
				if (value !== null) throw new DecodeError(path, 'empty response');
				return null;
			}
		);
	}

	async #write<T>(
		method: 'PATCH' | 'POST' | 'PUT' | 'DELETE',
		segments: string[],
		body: unknown,
		decode: Decoder<T>,
		tag?: string,
		query: Query = [],
		exact = false
	): Promise<T> {
		const init: RequestInit = {
			method,
			headers: {
				accept: 'application/json',
				...this.#trace,
				authorization: `Bearer ${this.#token}`,
				'content-type': 'application/json',
				...(tag ? { 'if-match': tag } : {})
			},
			body: body === undefined ? undefined : exactJson(body as JsonValue)
		};
		try {
			const response = await request(
				this.#fetch,
				this.#url(segments, query),
				init,
				this.#timeoutMs,
				false
			);
			return decodeAnswer(
				response.status === 204 ? null : await readJson(response, this.#maxAnswerBytes, exact),
				decode
			);
		} finally {
			this.#context = undefined;
			this.#json?.clear();
			this.#text?.clear();
		}
	}

	hierarchy(catalog: string, path?: string) {
		return this.#get(
			['catalogs', catalog, 'hierarchy'],
			path ? [['path', path]] : [],
			assets.hierarchy
		);
	}
	binding(scope: AssetScope) {
		return this.#versioned([...assetRoot(scope), 'binding'], assets.binding);
	}
	changeBinding(scope: AssetScope, tag: string, target?: PolarisTarget) {
		return this.#write(
			target ? 'PUT' : 'DELETE',
			[...assetRoot(scope), 'binding'],
			target,
			assets.binding,
			tag
		);
	}
	native(scope: AssetScope, kind: BrowseKind, page: PageRequest) {
		return this.#get(
			['catalogs', scope.catalog, 'native'],
			[...nativeQuery(scope, kind), ...pageQuery(page)],
			pageOf(assets.nativeName)
		);
	}
	nativeDetail(scope: AssetScope, kind: BrowseKind, name: string) {
		return this.#get(
			['catalogs', scope.catalog, 'native', 'detail'],
			[...nativeQuery(scope, kind), ['name', name]],
			assets.nativeDetail
		);
	}
	provisionRequests(scope: NamespaceScope, page: PageRequest) {
		return this.#get([...assetRoot(scope), 'provision'], pageQuery(page), pageOf(assets.provision));
	}
	provisionStatus(scope: NamespaceScope, id: string) {
		return this.#get([...assetRoot(scope), 'provision', id], [], assets.provision);
	}
	provision(scope: NamespaceScope, tag: string, body: ProvisionIn) {
		return this.#write('POST', [...assetRoot(scope), 'provision'], body, assets.provision, tag);
	}
	reviseProvision(scope: NamespaceScope, tag: string, id: string, action: 'retry' | 'cancel') {
		const path = [...assetRoot(scope), 'provision', id];
		return action === 'retry'
			? this.#write('POST', [...path, 'retry'], undefined, assets.provision, tag)
			: this.#write('DELETE', path, undefined, assets.provision, tag);
	}
	namespaceAssets(scope: NamespaceScope, page: PageRequest) {
		return this.#get([...assetRoot(scope), 'assets'], pageQuery(page), pageOf(assets.asset));
	}
	describeNative(scope: NamespaceScope, body: NativeAssetIn) {
		return this.#write('POST', [...assetRoot(scope), 'assets'], body, assets.asset);
	}
	describeCollection(id: string, body: CollectionAssetIn) {
		return this.#write('POST', ['collections', id, 'assets'], body, assets.asset);
	}
	asset(id: string) {
		return this.#get(['assets', id], [], assets.asset, { exact: true });
	}
	assetLocation(id: string) {
		return this.#get(['assets', id, 'location'], [], assets.location);
	}
	relationships(id: string, page: PageRequest) {
		return this.#get(['assets', id, 'relationships'], pageQuery(page), pageOf(assets.relationship));
	}
	relationship(id: string) {
		return this.#get(['relationships', id], [], assets.relationship);
	}
	relate(body: RelationshipIn) {
		return this.#write('POST', ['relationships'], body, assets.relationship);
	}
	mapping(id: string) {
		return this.#get(['mappings', id], [], assets.mapping);
	}
	mappings(schema: string, page: PageRequest) {
		return this.#get(['schemas', schema, 'mappings'], pageQuery(page), pageOf(assets.mapping));
	}
	publishMapping(schema: string, body: MappingIn) {
		return this.#write('POST', ['schemas', schema, 'mappings'], body, assets.mapping);
	}

	bindStorage(organization: string, id: string, profile: string) {
		return this.#write(
			'PUT',
			['organizations', organization, 'bindings'],
			{ organization_id: id, profile },
			operation
		);
	}

	storage(id: string) {
		return this.#get(['operations', id], [], operation);
	}

	retryStorage(id: string) {
		return this.#write('POST', ['operations', id, 'retry'], undefined, operation);
	}

	files(id: string, path: string, cursor: string | null) {
		return this.#get(
			['collections', id, 'files'],
			[['path', path], ...pageQuery({ cursor })],
			files
		);
	}

	async download(id: string, path: string, signal: AbortSignal) {
		const url = this.#url(['collections', id, 'download'], [['path', path]]);
		const controller = new AbortController();
		const timer = setTimeout(() => controller.abort(), this.#timeoutMs);
		let response: Response;
		try {
			response = await this.#fetch(url, {
				...this.#init('GET'),
				credentials: 'omit',
				redirect: 'error',
				signal: AbortSignal.any([signal, controller.signal])
			});
		} catch {
			throw unreachable();
		} finally {
			clearTimeout(timer);
		}
		if (!response.ok) await readText(response, this.#maxAnswerBytes);
		if (response.status !== 200 || !response.body) throw malformed();
		return response.body;
	}

	async #versioned<T>(segments: string[], decode: Decoder<T>) {
		const { body, tag } = await this.#read(segments, [], { exact: true });
		if (!tag || !/^"[a-f0-9]+"$/.test(tag)) throw malformed();
		return { value: decodeAnswer(body, decode), tag };
	}

	async #get<T>(
		segments: readonly string[],
		query: Query,
		decode: Decoder<T>,
		options: RequestOptions = {}
	): Promise<T> {
		return decodeAnswer((await this.#read(segments, query, options)).body, decode);
	}

	async #read(
		segments: readonly string[],
		query: Query,
		{ signal, exact = false }: RequestOptions
	): Promise<ReadAnswer> {
		const url = this.#url(segments, query);
		const cache = signal === undefined ? this.#json : undefined;
		// An exact parse keeps what a plain one rounds: the two never share an answer.
		const key = exact ? `exact ${url.href}` : url.href;
		return this.#memo(cache, key, async () => {
			const response = await request(
				this.#fetch,
				url,
				this.#init('GET'),
				this.#timeoutMs,
				true,
				signal
			);
			return {
				body: await readJson(response, this.#maxAnswerBytes, exact),
				tag: response.headers.get('etag')
			};
		});
	}

	#url(segments: readonly string[], query: Query): URL {
		return apiUrl(this.#baseUrl, segments, query);
	}

	#init(method: 'GET'): RequestInit {
		return {
			method,
			headers: {
				...this.#trace,
				accept: 'application/json',
				authorization: `Bearer ${this.#token}`
			}
		};
	}

	#memo<T>(
		cache: Map<string, Promise<T>> | undefined,
		key: string,
		load: () => Promise<T>
	): Promise<T> {
		if (cache === undefined) return load();
		const cached = cache.get(key);
		if (cached !== undefined) return cached;
		const loaded = load();
		cache.set(key, loaded);
		return loaded;
	}
}

export interface ExchangeOptions {
	traceparent?: string | null;
	baseUrl: string;
	fetch?: typeof fetch;
	timeoutMs: number;
}

/** Exchange a company ID token for a Huron token (`POST /api/v1/auth/exchange`). */
export async function exchange(
	companyToken: string,
	options: ExchangeOptions
): Promise<ExchangeOut> {
	const url = apiUrl(options.baseUrl, ['auth', 'exchange'], []);
	const init: RequestInit = {
		method: 'POST',
		headers: {
			...traceHeaders(options.traceparent),
			accept: 'application/json',
			'content-type': 'application/json'
		},
		body: JSON.stringify({ company_token: companyToken })
	};
	const response = await request(
		options.fetch ?? globalThis.fetch,
		url,
		init,
		options.timeoutMs,
		false
	);
	return decodeAnswer(await readJson(response, MAX_ANSWER_BYTES), exchangeOut);
}

type Query = ReadonlyArray<readonly [string, string]>;

/** Codes of the socket errors undici reports when a kept-alive connection was reset. */
const RESET_CODES = new Set(['ECONNRESET', 'EPIPE', 'UND_ERR_SOCKET']);

/**
 * Characters a segment must not hold even encoded: the API server decodes `%2F` before routing,
 * so `catalog('x/grants')` would reach another endpoint; `\` and `%` invite the same in proxies.
 */
const STRUCTURAL = /[/\\%]/;

function apiUrl(baseUrl: string, segments: readonly string[], query: Query): URL {
	const path = segments.map((segment) => encodeURIComponent(checkSegment(segment))).join('/');
	const url = new URL(`${baseUrl}/api/v1/${path}`);
	for (const [key, value] of query) url.searchParams.append(key, value);
	return url;
}

function checkSegment(segment: string): string {
	if (segment === '' || segment === '.' || segment === '..' || STRUCTURAL.test(segment)) {
		throw new HuronApiError({
			status: 400,
			code: 'INVALID_SEGMENT',
			title: 'Invalid path segment'
		});
	}
	return segment;
}

function schemaRegistry(org: string) {
	return org ? ['organizations', org, 'schemas'] : ['platform', 'schemas'];
}

function schemaQuery({ name, latest, ...page }: SchemaQuery): Query {
	const params: [string, string][] = [];
	if (name) params.push(['name', name]);
	if (latest) params.push(['latest', 'true']);
	return [...pageQuery(page), ...params];
}

function pageQuery({ cursor, limit }: PageRequest): Query {
	const query: Array<readonly [string, string]> = [];
	if (cursor) query.push(['cursor', cursor]);
	if (limit !== undefined) query.push(['limit', String(limit)]);
	return query;
}

function browseQuery({ sort, order, ...page }: BrowseQuery): Query {
	return [
		...pageQuery(page),
		...(sort === undefined ? [] : [['sort', sort] as const]),
		...(order === undefined ? [] : [['order', order] as const])
	];
}

async function request(
	fetcher: typeof fetch,
	url: URL,
	init: RequestInit,
	timeoutMs: number,
	idempotent: boolean,
	signal?: AbortSignal
): Promise<Response> {
	const attempt = () => {
		const timeout = AbortSignal.timeout(timeoutMs);
		return fetcher(url, {
			...init,
			credentials: 'omit',
			redirect: 'error',
			signal: signal === undefined ? timeout : AbortSignal.any([timeout, signal])
		});
	};
	try {
		return await attempt();
	} catch (failure) {
		if (!idempotent || signal?.aborted || !isConnectionReset(failure)) throw unreachable();
	}
	try {
		return await attempt();
	} catch {
		throw unreachable();
	}
}

function isConnectionReset(failure: unknown): boolean {
	const cause = failure instanceof Error ? failure.cause : undefined;
	for (const candidate of [failure, cause]) {
		if (typeof candidate === 'object' && candidate !== null && 'code' in candidate) {
			if (typeof candidate.code === 'string' && RESET_CODES.has(candidate.code)) return true;
		}
	}
	return false;
}

function unreachable(): HuronApiError {
	return new HuronApiError({
		status: 503,
		code: 'API_UNREACHABLE',
		title: 'Huron API unreachable'
	});
}

async function readText(response: Response, maxBytes: number): Promise<string> {
	let text: string;
	try {
		text = await boundedText(response, maxBytes);
	} catch (failure) {
		if (failure instanceof HuronApiError) throw failure;
		throw unreachable();
	}
	if (!response.ok) throw problem(response, text);
	return text;
}

/**
 * The body as UTF-8 text, read until it holds more than `maxBytes`: then the rest is never
 * read, and the answer fails as too large.
 */
async function boundedText(response: Response, maxBytes: number): Promise<string> {
	if (Number(response.headers.get('content-length') ?? '') > maxBytes) {
		await response.body?.cancel();
		throw tooLarge();
	}
	if (response.body === null) return '';
	const reader = response.body.getReader();
	const decoder = new TextDecoder();
	let size = 0;
	let text = '';
	for (;;) {
		const { done, value } = await reader.read();
		if (done) return text + decoder.decode();
		size += value.byteLength;
		if (size > maxBytes) {
			await reader.cancel();
			throw tooLarge();
		}
		text += decoder.decode(value, { stream: true });
	}
}

async function readJson(response: Response, maxBytes: number, exact = false): Promise<JsonValue> {
	const text = await readText(response, maxBytes);
	const body = exact ? parseJsonExactly(text) : parseJson(text);
	if (body === undefined) throw malformed();
	return body;
}

function problem(response: Response, text: string): HuronApiError {
	const contentType = response.headers.get('content-type') ?? '';
	const body = parseJson(text);
	if (contentType.includes('application/problem+json') && isJsonObject(body)) {
		const { code, title, detail, context } = body;
		if (typeof code === 'string' && code !== '') {
			const details = isJsonObject(context) ? context : {};
			const requestId = details.request_id;
			return new HuronApiError({
				status: response.status,
				code,
				title: typeof title === 'string' ? title : '',
				detail: typeof detail === 'string' ? detail : '',
				context: details,
				...(typeof requestId === 'string' ? { requestId } : {})
			});
		}
	}
	return new HuronApiError({
		status: response.status,
		code: 'HTTP',
		title: response.statusText || `HTTP ${response.status}`
	});
}

function malformed(): HuronApiError {
	return new HuronApiError({ status: 502, code: 'HTTP', title: 'Malformed API answer' });
}

function tooLarge(): HuronApiError {
	return new HuronApiError({ status: 502, code: 'HTTP', title: 'API answer too large' });
}

function decodeAnswer<T>(body: JsonValue, decode: Decoder<T>): T {
	try {
		return decode(body, 'answer');
	} catch (failure) {
		if (failure instanceof DecodeError) throw malformed();
		throw failure;
	}
}

function pageOf<T>(item: Decoder<T>): Decoder<Page<T>> {
	return (value, path) => {
		const fields = new JsonFields(value, path);
		return {
			items: fields.get('items', asArray(item)),
			next_cursor: fields.nullableString('next_cursor')
		};
	};
}

const schemaDocument: Decoder<JsonSchemaDocument> = asObject;

const schemaRef: Decoder<SchemaRef> = (value, path) => {
	const f = new JsonFields(value, path);
	return { id: f.string('id'), name: f.string('name'), version: f.integer('version') };
};

const organization: Decoder<Organization> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		catalog_count: f.integer('catalog_count'),
		created_at: f.string('created_at'),
		created_by: f.string('created_by'),
		declared: f.boolean('declared'),
		description: f.string('description'),
		display_name: f.string('display_name'),
		id: f.string('id'),
		name: f.string('name'),
		version: f.integer('version')
	};
};

const catalog: Decoder<Catalog> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		...(f.raw('storage') === undefined ? {} : { storage: f.boolean('storage') }),
		created_at: f.string('created_at'),
		created_by: f.string('created_by'),
		description: f.string('description'),
		display_name: f.string('display_name'),
		id: f.string('id'),
		name: f.string('name'),
		namespace_count: f.integer('namespace_count'),
		organization: f.string('organization'),
		schema: f.get('schema', schemaRef),
		version: f.integer('version')
	};
};

const namespace: Decoder<Namespace> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		catalog: f.string('catalog'),
		collection_count: f.integer('collection_count'),
		collections_allowed: f.boolean('collections_allowed'),
		created_at: f.string('created_at'),
		created_by: f.string('created_by'),
		id: f.string('id'),
		identifier: f.string('identifier'),
		name: f.string('name'),
		namespace_count: f.integer('namespace_count'),
		organization: f.string('organization'),
		parent: f.string('parent'),
		path: f.string('path'),
		version: f.integer('version')
	};
};

const collectionProblem: Decoder<CollectionProblem> = (value, path) => {
	const f = new JsonFields(value, path);
	return { message: f.string('message'), path: f.string('path'), rule: f.string('rule') };
};

const collection: Decoder<Collection> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		activated_at: f.nullableString('activated_at'),
		...(f.raw('storage') === undefined ? {} : { storage: f.nullableString('storage') }),
		catalog: f.string('catalog'),
		created_at: f.string('created_at'),
		created_by: f.string('created_by'),
		schema_id: f.nullableString('schema_id'),
		id: f.string('id'),
		identifier: f.string('identifier'),
		metadata: f.object('metadata'),
		name: f.string('name'),
		namespace: f.string('namespace'),
		organization: f.string('organization'),
		problems: f.get('problems', asArray(collectionProblem)),
		schema: f.get('schema', schemaRef),
		schema_override: f.nullableObject('schema_override'),
		state: f.string('state'),
		updated_at: f.string('updated_at'),
		version: f.integer('version')
	};
};

const auditEntry: Decoder<AuditEntry> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		action: f.string('action'),
		actor: f.string('actor'),
		at: f.string('at'),
		catalog_id: f.nullableString('catalog_id'),
		detail: f.object('detail'),
		id: f.nullableInteger('id'),
		object_id: f.nullableString('object_id'),
		object_type: f.string('object_type'),
		organization_id: f.nullableString('organization_id')
	};
};

const operation: Decoder<StorageOperation> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		id: f.string('id'),
		organization_id: f.string('organization_id'),
		catalog_id: f.nullableString('catalog_id'),
		kind: f.get('kind', asOneOf(['organization', 'catalog', 'namespace', 'collection'] as const)),
		path: f.string('path'),
		state: f.get('state', asOneOf(['pending', 'ready', 'blocked'] as const)),
		writer_group: f.string('writer_group')
	};
};
const files: Decoder<StorageFiles> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		next_cursor: f.nullableString('next_cursor'),
		items: f.get(
			'items',
			asArray((item, key) => {
				const row = new JsonFields(item, key);
				return {
					name: row.string('name'),
					size: row.integer('size'),
					directory: row.boolean('directory'),
					readable: row.boolean('readable')
				};
			})
		)
	};
};

const comparison: Decoder<SchemaComparison> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		current: f.integer('current'),
		previous: f.raw('previous') === null ? null : f.integer('previous'),
		truncated: f.boolean('truncated'),
		items: f.get(
			'items',
			asArray((item, key) => {
				const row = new JsonFields(item, key);
				return {
					path: row.string('path'),
					action: row.string('action'),
					before: row.string('before'),
					after: row.string('after')
				};
			})
		)
	};
};

const schemaPreview: Decoder<SchemaPreview> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		comparison: f.get('comparison', comparison),
		resolved: f.object('resolved'),
		latest_id: f.nullableString('latest_id'),
		catalogs: f.integer('catalogs'),
		pins: f.integer('pins'),
		children: f.integer('children')
	};
};

const schemaEntry: Decoder<SchemaEntry> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		created_at: f.string('created_at'),
		created_by: f.string('created_by'),
		document: f.object('document'),
		extends_id: f.nullableString('extends_id'),
		id: f.string('id'),
		name: f.string('name'),
		organization_id: f.nullableString('organization_id'),
		scope: f.string('scope'),
		version: f.integer('version')
	};
};

const organizationGroups: Decoder<OrganizationGroups> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		catalog_admin: f.strings('catalog_admin'),
		contributor: f.strings('contributor'),
		org_admin: f.strings('org_admin'),
		reader: f.strings('reader')
	};
};

const grantSource: Decoder<GrantSource> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		group: f.string('group'),
		role: f.get('role', asOneOf(ROLES)),
		scope: f.get('scope', asOneOf(ROLE_SCOPES))
	};
};

const grantSources: Decoder<GrantSource[]> = (value, path) =>
	new JsonFields(value, path).get('items', asArray(grantSource));

const userGrant: Decoder<UserGrant> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		user_id: f.string('user_id'),
		role: f.get('role', asOneOf(ROLES)),
		scope: f.get('scope', asOneOf(ROLE_SCOPES))
	};
};

const roleGrant: Decoder<RoleGrant> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		role: f.string('role'),
		scope: f.string('scope'),
		scope_id: f.nullableString('scope_id')
	};
};

export type GrantTarget = ['platform'] | ['organizations' | 'catalogs', string];

const assignment: Decoder<RecomputeOut> = (value, path) => {
	const result = new JsonFields(value, path);
	result.get('assigned', catalog);
	const f = new JsonFields(result.object('recompute'), path + '.recompute');
	return {
		changed: f.integer('changed'),
		active: f.integer('active'),
		incomplete: f.integer('incomplete')
	};
};
const match: Decoder<DiscoveryHit> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		id: f.string('id'),
		catalog: f.string('catalog'),
		kind: f.get('kind', asOneOf(DISCOVERY_KINDS)),
		asset_kind: f.get(
			'asset_kind',
			asNullable(asOneOf(['collection', 'icechunk', 'iceberg'] as const))
		),
		level: f.nullableString('level'),
		path: f.string('path'),
		title: f.string('title'),
		excerpt: f.string('excerpt'),
		reason: f.string('reason'),
		state: f.string('state')
	};
};
// Only API-defined counts cross the page boundary. Hidden and absent kinds stay absent.
const visibleCounts: Decoder<Record<string, number>> = (value, path) => {
	const f = new JsonFields(value, path);
	const counts: Record<string, number> = {};
	for (const key of DISCOVERY_KINDS) {
		const count = f.nullableInteger(key);
		if (count !== null && count > 0) counts[key] = count;
	}
	return counts;
};
const discovery: Decoder<Discovery> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		items: f.get('items', asArray(match)),
		suggestion: f.nullableString('suggestion'),
		next_cursor: f.nullableString('next_cursor'),
		drafts_allowed: f.boolean('drafts_allowed'),
		facets: f.get('facets', asNullable(visibleCounts))
	};
};
const deployment: Decoder<Deployment> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		modules: f.strings('modules'),
		authorization_mode: f.string('authorization_mode'),
		organizations_managed: f.boolean('organizations_managed'),
		group_assignments: f.boolean('group_assignments'),
		user_assignments: f.boolean('user_assignments'),
		collection_files: f.boolean('collection_files')
	};
};

const whoAmI: Decoder<WhoAmI> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		...(f.raw('raw_profiles') === undefined ? {} : { raw_profiles: f.strings('raw_profiles') }),
		...(f.raw('authorization_mode') === undefined
			? {}
			: { authorization_mode: f.string('authorization_mode') }),
		...(f.raw('organizations_managed') === undefined
			? {}
			: { organizations_managed: f.boolean('organizations_managed') }),
		groups: f.strings('groups'),
		name: f.string('name'),
		roles: f.get('roles', asArray(roleGrant)),
		user_id: f.nullableString('user_id'),
		subject: f.string('subject')
	};
};

const exchangeOut: Decoder<ExchangeOut> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		expires_at: f.string('expires_at'),
		groups: f.strings('groups'),
		huron_token: f.string('huron_token'),
		name: f.string('name'),
		subject: f.string('subject')
	};
};

const applicationContext: Decoder<ApplicationContext> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		whoami: f.get('whoami', whoAmI),
		organizations: f.get('organizations', pageOf(organization))
	};
};

const explorerProjection: Decoder<ExplorerProjection> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		namespaces: f.get(
			'namespaces',
			asArray((item, itemPath) => {
				const row = new JsonFields(item, itemPath);
				return { name: row.string('name'), path: row.string('path'), empty: row.boolean('empty') };
			})
		),
		namespaces_next: f.nullableString('namespaces_next'),
		collections: f.strings('collections'),
		collections_next: f.nullableString('collections_next')
	};
};

const catalogExplorer: Decoder<CatalogExplorer> = (value, path) => {
	const f = new JsonFields(value, path);
	return {
		catalog: f.get('catalog', catalog),
		choices: f.get(
			'choices',
			asArray((item, itemPath) => {
				const row = new JsonFields(item, itemPath);
				return { name: row.string('name'), display_name: row.string('display_name') };
			})
		),
		more_catalogs: f.boolean('more_catalogs'),
		root: f.get('root', explorerProjection)
	};
};

/** Forward only standard W3C version 00 trace context to the Huron API. */
function traceHeaders(value?: string | null): Record<string, string> {
	if (!value) return {};
	const match = /^00-([a-f0-9]{32})-([a-f0-9]{16})-[a-f0-9]{2}$/.exec(value);
	if (!match || /^0+$/.test(match[1]) || /^0+$/.test(match[2])) return {};
	return { traceparent: value };
}

type AssetScope = { catalog: string; path?: string };
type NamespaceScope = Required<AssetScope>;
function assetRoot(scope: AssetScope) {
	return ['catalogs', scope.catalog, ...(scope.path ? ['namespaces', scope.path] : [])];
}
function nativeQuery({ path }: AssetScope, kind: BrowseKind): Query {
	return path
		? [
				['kind', kind],
				['path', path]
			]
		: [['kind', kind]];
}
