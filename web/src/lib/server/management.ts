import { createHash } from 'node:crypto';
import { error, fail, redirect, type RequestEvent } from '@sveltejs/kit';
import { base } from '$app/paths';
import { type Backend, isRole, type Role, type RecomputeOut } from '$api/types';
import { schemaView } from '$lib/schema-view';
import { capabilities } from '$lib/capabilities';
import { exactJson, isJsonDocument } from '$lib/json';
import { grantOptions, tasks, type Task, type PublicationReview } from '$lib/management';
import { match as segment } from '../../params/segment';
import { match as dotted } from '../../params/dotted';
import { match as uuid } from '../../params/uuid';
import { api, guarded, fail as failRead } from './guard';
import { formToken, submission } from './forms';
import { requestCookies } from './cookies';
import { HuronApiError, type GrantTarget, type HuronApi } from './huron-api';
import { parseJsonExactly } from './json';
import { authoredVersion, versionOptions } from './schema-editor';
import { schemaProblems } from './schema-problems';

const details = ['name', 'display', 'description'];
const fields: Record<Task, string[]> = {
	organization: details,
	catalog: [...details, 'backend'],
	namespace: ['name', 'allowed', 'backend'],
	policy: ['allowed'],
	collection: ['name', 'title'],
	activate: [],
	metadata: ['document'],
	override: ['document'],
	schema: [
		'name',
		'document',
		'inheritance',
		'parent',
		'versionId',
		'confirmation',
		'edit',
		'validate'
	],
	assign: ['schema', 'versionId', 'confirmation'],
	pin: ['schema', 'versionId'],
	access: ['role', 'source', 'subject', 'change']
};

function selection(event: RequestEvent) {
	const { task } = event.params;
	if (!task || !Object.hasOwn(tasks, task)) error(404);
	const query = event.url.searchParams;
	const org = query.get('org') ?? '',
		series = query.get('series') ?? '',
		catalog = query.get('catalog') ?? '',
		path = query.get('path') ?? '',
		identifier = query.get('identifier') ?? '';
	if (
		(org && !segment(org)) ||
		(query.has('series') && (task !== 'schema' || !segment(series))) ||
		(catalog && !segment(catalog)) ||
		(path && !dotted(path)) ||
		(identifier && !dotted(identifier))
	)
		error(400);
	if (
		(org && catalog) ||
		(path && task !== 'namespace' && task !== 'collection' && task !== 'policy')
	)
		error(400);
	const onCollection = ['pin', 'activate', 'override', 'metadata'].includes(task);
	const onCatalog = onCollection || ['namespace', 'policy', 'collection', 'assign'].includes(task);
	if (onCollection !== Boolean(identifier) || (onCatalog !== Boolean(catalog) && task !== 'access'))
		error(400);
	if ((task === 'policy' || task === 'collection') && !path) error(400);
	if ((task === 'catalog' && !org) || (org && !['catalog', 'access', 'schema'].includes(task)))
		error(400);
	const key = JSON.stringify([task, org, catalog, path, identifier, series]);
	return { task: task as Task, org, catalog, path, identifier, series, key };
}
type Selection = ReturnType<typeof selection>;
type DirectGroups = Partial<Record<Role, string[]>>;

async function groups(client: HuronApi, scope: GrantTarget): Promise<DirectGroups> {
	if (scope[0] === 'platform') return { platform_admin: await client.platformGroups() };
	if (scope[0] === 'organizations') return client.organizationGrants(scope[1]);
	const direct: DirectGroups = {};
	for (const row of await client.catalogGrantSources(scope[1])) {
		if (row.scope === 'catalog') (direct[row.role] ??= []).push(row.group);
	}
	return direct;
}

/** Resolve the route again on submission. The API makes the final permission decision. */
async function context(event: RequestEvent, selection: Selection) {
	const { task, org, catalog, path, identifier, series, key } = selection;
	const client = api(event);
	const [account, cat] = await Promise.all([
		client.whoami(),
		catalog ? client.catalogForEdit(catalog) : null
	]);
	const mode = account.authorization_mode ?? 'directory';
	const owner = cat?.value.organization ?? org;
	const organization = owner ? await client.organizationForEdit(owner) : null;
	const allowed = capabilities(account.roles, {
		organizationId: organization?.value.id,
		catalogId: cat?.value.id
	});
	const scope: GrantTarget = catalog
		? ['catalogs', catalog]
		: org
			? ['organizations', org]
			: ['platform'];
	const { roles, sources } = grantOptions(
		allowed,
		mode,
		catalog ? 'catalog' : org ? 'organization' : 'platform',
		organization?.value.declared
	);
	const permitted: Record<Task, boolean> = {
		organization: allowed.platformAdmin && !account.organizations_managed,
		catalog: allowed.administerOrganization,
		namespace: allowed.administerCatalog,
		policy: allowed.administerCatalog,
		collection: allowed.contribute,
		activate: allowed.contribute,
		pin: allowed.contribute,
		metadata: allowed.contribute,
		override: allowed.contribute,
		schema: org ? allowed.administerOrganization : allowed.platformAdmin,
		assign: allowed.administerCatalog,
		access: !!roles.length
	};
	if (!permitted[task]) error(403);
	const features = task === 'catalog' || task === 'namespace' ? await client.deployment() : null;
	const latest = series ? await authoredVersion(client, org, series) : null;
	const ns = path ? await client.namespaceForEdit(catalog, path) : null;
	if (task === 'collection' && !ns?.value.collections_allowed) error(409);
	const record = identifier ? await client.collectionForEdit(catalog, identifier) : null;
	if (task === 'activate' && record?.value.state !== 'draft') error(409);
	const target = record ?? ns ?? cat ?? organization;
	const id = target?.value.id ?? 'platform';
	const direct = task === 'access' && sources.includes('group') ? await groups(client, scope) : {};
	const tag =
		task === 'schema'
			? JSON.stringify([latest?.id, latest?.version ?? 0])
			: task === 'access'
				? createHash('sha256')
						.update(JSON.stringify([mode, direct]))
						.digest('hex')
				: (target?.tag ?? 'new');
	const override =
		task === 'override' && isJsonDocument(record?.value.schema_override)
			? exactJson(record.value.schema_override, 2)
			: '';
	if (override.length > 65536) error(413);
	const data = {
		task,
		polaris: features?.modules.includes('polaris') ?? false,
		files: features?.collection_files ?? false,
		org: owner,
		catalog,
		path,
		identifier,
		id,
		tag,
		roles,
		sources,
		organization: owner || requestCookies(event).rememberedOrganization(),
		csrf: formToken(event, key, id, tag),
		collections: ns?.value.collection_count ?? 0,
		children: ns?.value.namespace_count ?? 0,
		allowed: ns?.value.collections_allowed ?? false,
		override,
		latest,
		currentSchema: record ? (record.value.schema_id ?? '') : (cat?.value.schema.id ?? ''),
		problems: record?.value.problems.length ?? 0
	};
	return { scope, direct, data };
}

export async function managementView(event: RequestEvent) {
	const selected = selection(event);
	const { data } = await guarded(event, context(event, selected));
	const client = api(event);
	const choices = ['assign', 'pin', 'schema'].includes(data.task)
		? await guarded(
				event,
				versionOptions(client, data.org, data.latest?.parent ?? data.currentSchema)
			)
		: { options: [], more: false };
	const query = new URLSearchParams();
	for (const key of ['org', 'catalog', 'path', 'identifier', 'series'] as const)
		if (selected[key]) query.set(key, selected[key]);
	return {
		...data,
		...choices,
		query: query.toString()
	};
}

type Context = Awaited<ReturnType<typeof context>>;
type Values = Record<string, string>;
class Invalid extends Error {}

function document(text: string) {
	const value = parseJsonExactly(text);
	if (value === undefined)
		throw new Invalid('Enter valid JSON. Use double quotes around keys and text.');
	try {
		if (isJsonDocument(value)) {
			exactJson(value);
			return value;
		}
	} catch {
		throw new Invalid('The document has too many nested fields.');
	}
	throw new Invalid('Enter a JSON object with valid field values.');
}

async function changeAccess(client: HuronApi, ctx: Context, form: Values) {
	const { role, source, subject, change } = form;
	const { data, scope, direct } = ctx;
	if (
		!isRole(role) ||
		!data.roles.includes(role) ||
		!data.sources.some((option) => option === source) ||
		!['grant', 'revoke'].includes(change)
	)
		error(400);
	const add = change === 'grant';
	if (!subject?.trim() || subject !== subject.trim())
		throw new Invalid('Enter an account ID or group without surrounding spaces.');
	if (source === 'user') {
		if (!uuid(subject)) throw new Invalid('Enter the account UUID shown in the user profile.');
		await client.changeUser(scope, role, subject, add);
	} else {
		const previous = direct[role] ?? [];
		if (add === previous.includes(subject))
			throw new Invalid(
				add
					? 'This group already has that role.'
					: 'This group has no direct grant for that role here.'
			);
		await client.changeGroups(
			scope,
			role,
			add ? [...previous, subject] : previous.filter((g) => g !== subject),
			previous
		);
	}
}

async function publish(event: RequestEvent, ctx: Context, form: Values) {
	const { id, tag, org, latest } = ctx.data;
	const { name, inheritance, parent } = form;
	if (latest && name !== latest.name) error(400);
	if (latest?.document === null) error(413);
	if (inheritance !== 'base' && inheritance !== 'extend') error(400);
	if (inheritance === 'extend' && !parent)
		throw new Invalid('Choose an exact parent version to extend.');
	if (name === 'huron-base' && parent) throw new Invalid('Use huron-base without a parent.');
	if (!org && name !== 'huron-base' && !parent)
		throw new Invalid('Choose a parent for this platform schema.');
	const body = {
		name,
		document: document(form.document),
		extends_id: parent || null,
		expected_version: latest?.version ?? 0
	};
	if (form.validate !== undefined) {
		if (form.validate !== 'yes' || form.confirmation || form.edit) error(400);
		await api(event).validateSchema(org, body);
		return { validated: true, review: null, preview: null, confirmation: '' };
	}
	const confirmation = formToken(
		event,
		'publish',
		org,
		id,
		tag,
		name,
		inheritance,
		parent,
		form.document,
		String(body.expected_version)
	);
	if (form.edit === 'yes') return { review: null, preview: null, confirmation: '' };
	const client = api(event);
	if (!form.confirmation) {
		const { resolved, ...outcome } = await client.previewSchema(org, body);
		if (
			outcome.latest_id !== (latest?.id ?? null) ||
			outcome.comparison.previous !== (latest?.version ?? null) ||
			outcome.comparison.current !== body.expected_version + 1
		)
			throw new Invalid('The preview no longer matches this version. Review the latest rules.');
		const review: PublicationReview = { ...outcome, resolved: schemaView(resolved) };
		return { review, preview: null, confirmation };
	}
	if (form.confirmation !== confirmation)
		throw new Invalid('Review these rules again before you publish.');
	const version = await client.publishSchema(org, body);
	redirect(303, base + '/schemas/' + version.id + (org ? '?organization=' + org : ''));
}

async function execute(event: RequestEvent, ctx: Context, form: Values) {
	const client = api(event);
	const { task, id, tag, org, catalog, path, identifier } = ctx.data;
	const catalogUrl = base + '/catalogs/' + catalog;
	const collectionUrl = catalogUrl + '/collections/' + identifier;
	const { name, display, description, schema } = form;
	if (fields[task].includes('name') && !segment(name ?? ''))
		throw new Invalid(
			'Use 1–63 lowercase letters, numbers, underscores or hyphens. Start with a letter or number.'
		);
	const backend = form.backend ?? 'inherit';
	if (
		backend !== 'inherit' &&
		!(backend === 'filesystem' && ctx.data.files) &&
		!(backend === 'polaris' && ctx.data.polaris)
	)
		throw new Invalid('Choose an available backend.');
	const selected: { backend?: Backend } = backend === 'inherit' ? {} : { backend };
	const details = {
		name,
		...(display?.trim() ? { display_name: display } : {}),
		description: description ?? ''
	};
	if (form.allowed !== undefined && form.allowed !== 'on') error(400);
	if ((schema && !uuid(schema)) || (form.parent && !uuid(form.parent)))
		throw new Invalid('Choose a registered version or enter its UUID.');
	switch (task) {
		case 'organization':
			await client.createOrganization(details);
			redirect(303, base + '/orgs/' + name);
		case 'catalog':
			await client.createCatalog(org, { ...details, ...selected });
			redirect(303, base + '/catalogs/' + name);
		case 'namespace': {
			const created = await client.createNamespace(catalog, {
				...selected,
				parent: path,
				name,
				collections_allowed: !!form.allowed
			});
			redirect(303, catalogUrl + '/namespaces/' + created.path);
		}
		case 'policy':
			if (ctx.data.allowed !== !!form.allowed)
				await client.configureNamespace(catalog, path, tag, !!form.allowed);
			redirect(303, catalogUrl + '/namespaces/' + path);
		case 'collection':
			await client.createCollection(catalog, path, {
				name,
				metadata: form.title ? { title: form.title } : {}
			});
			redirect(303, catalogUrl + '/collections/' + path + '.' + name + '/metadata');
		case 'activate':
			await client.activateCollection(id, tag);
			redirect(303, collectionUrl);
		case 'metadata': {
			const metadata = document(form.document);
			if (!Object.keys(metadata).length) throw new Invalid('Enter at least one field to change.');
			await client.updateCollection(id, tag, { metadata });
			redirect(303, collectionUrl + '/metadata');
		}
		case 'override':
			if (form.document !== ctx.data.override)
				await client.updateCollection(id, tag, {
					schema_override: form.document?.trim() ? document(form.document) : null
				});
			redirect(303, collectionUrl + '/schema');
		case 'schema':
			return publish(event, ctx, form);
		case 'assign': {
			if (!schema) throw new Invalid('Choose a registered version.');
			const confirmation = formToken(event, 'assign', id, tag, schema);
			if (!form.confirmation)
				return {
					review: null,
					preview: await client.assignSchema(catalog, schema, tag, true),
					confirmation
				};
			if (form.confirmation !== confirmation)
				throw new Invalid('Preview this version again before assigning it.');
			await client.assignSchema(catalog, schema, tag, false);
			redirect(303, catalogUrl + '/schema');
		}
		case 'pin':
			if (schema === undefined) error(400);
			if (schema !== ctx.data.currentSchema)
				await client.updateCollection(id, tag, { schema_id: schema || null });
			redirect(303, collectionUrl + '/schema');
		case 'access':
			await changeAccess(client, ctx, form);
			redirect(
				303,
				catalog ? catalogUrl + '/access' : org ? base + '/orgs/' + org + '/access' : base + '/admin'
			);
	}
}

export async function applyManagement(event: RequestEvent) {
	const selected = selection(event);
	const keys = fields[selected.task];
	const form = await submission(event, selected.key, keys, ['id', 'tag']);
	if (keys.some((k) => form[k]?.length > 65536)) error(413);
	if (form.inheritance === 'base') form.parent = '';
	const versionField = selected.task === 'schema' ? 'parent' : 'schema';
	if (form[versionField] === 'other' && form.versionId?.trim())
		form[versionField] = form.versionId.trim();
	const ctx = await guarded(event, context(event, selected));
	if (ctx.data.id !== form.id) error(409);
	const values: Values = Object.fromEntries(
		keys
			.filter((k) => k !== 'confirmation' && k !== 'validate' && form[k] !== undefined)
			.map((k) => [k, form[k]])
	);
	const issue = (status: number, message: string, problems?: ReturnType<typeof schemaProblems>) =>
		fail(status, {
			message,
			...(problems?.length ? { problems } : {}),
			values,
			review: null,
			preview: null as RecomputeOut | null,
			confirmation: ''
		});
	const conflict =
		selected.task !== 'schema'
			? 'This record changed. Review its current settings before submitting again.'
			: selected.series
				? 'The latest version changed. Compare your edits with the current rules and review again.'
				: 'This schema name is already in use. Open the schema and select New version.';
	if (form.tag !== ctx.data.tag) return issue(412, conflict);
	try {
		const result = await execute(event, ctx, form);
		return { values, message: '', ...result };
	} catch (failure) {
		if (failure instanceof Invalid) return issue(422, failure.message);
		if (!(failure instanceof HuronApiError)) throw failure;
		if (failure.status === 412 || failure.status === 428) return issue(412, conflict);
		if (selected.task === 'schema') {
			if (failure.status === 422 && failure.code === 'SCHEMA_INVALID') {
				const problems = schemaProblems(failure.context, form.document);
				return issue(422, 'Check the schema against the supported JSON Schema rules.', problems);
			}
			if (failure.status === 409) return issue(409, conflict);
			if (failure.code === 'SCHEMA_SCOPE')
				return issue(422, 'Choose a version with all its parents in this organization.');
			if (failure.code === 'SCHEMA_INCOMPATIBLE')
				return issue(422, 'Check the parent rules. Keep the type of each required parent field.');
			if (failure.code === 'SCHEMA_INVALID')
				return issue(
					422,
					'Check the schema document. Use an object schema with supported field types and constraints.'
				);
			if (failure.status === 404) return issue(422, 'Choose an available parent version.');
		}
		if (failure.status === 409)
			return issue(
				409,
				'This change conflicts with an existing name, policy or assignment. Check the current settings.'
			);
		if (failure.status === 400 || failure.status === 422)
			return issue(
				422,
				'Check the names, permissions and schema requirements. Your changes were not saved.'
			);
		if (failure.status >= 500)
			return issue(503, 'Save status unknown. Check the current values before submitting again.');
		failRead(event, failure);
	}
}
