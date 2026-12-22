import { error, type RequestEvent } from '@sveltejs/kit';
import { base } from '$app/paths';
import type {
	AssetOut,
	BrowseKind,
	NativeDetailOut,
	NativeName,
	ProvisionOut,
	Page
} from '$api/types';
import { BROWSE_PAGE_SIZE, cursorParam } from '$lib/paging';
import { shortened } from '$lib/format';
import { stringField } from '$lib/json';
import { match as uuid } from '../../params/uuid';
import { api, guarded, degrade, fail as failRead } from './guard';
import { HuronApiError } from './huron-api';
import { isJsonObject, parseJsonExactly } from './json';
import { Invalid, reviewed, signed, saveAsset, validID } from './asset-forms';

type Scope = { catalog: string; path?: string };
type View = 'local' | 'link' | 'requests' | BrowseKind;
export type HierarchyPage = Awaited<ReturnType<typeof hierarchyPage>>;
const kinds: View[] = ['local', 'link', 'requests', 'namespace', 'icechunk', 'iceberg'];

function scope(event: RequestEvent): Scope {
	const { catalog, path } = event.params;
	if (!catalog) error(404);
	return { catalog, path };
}
function select(url: URL, path?: string) {
	const params = url.searchParams;
	const view = params.get('view') ?? (path ? 'local' : 'namespace');
	const name = params.get('name');
	const request = params.get('request');
	if (!kinds.some((k) => view === k) || (!path && !['link', 'namespace'].includes(view)))
		error(400);
	if (
		name !== null &&
		(!name ||
			name.length > 1024 ||
			name.includes('\0') ||
			!['namespace', 'icechunk', 'iceberg'].includes(view))
	)
		error(400);
	if (request !== null && (!uuid(request) || view !== 'requests')) error(400);
	return { view: view as View, name, request };
}

function summary(item: AssetOut) {
	const title = stringField(item.metadata, 'title')?.trim();
	return {
		id: item.id,
		reference: item.reference,
		kind: item.kind,
		level: item.level,
		title: title ? shortened(title, 200) : null
	};
}

async function current(event: RequestEvent, scope: Scope) {
	const client = api(event);
	const [permissions, features] = await Promise.all([
		client.hierarchy(scope.catalog, scope.path),
		client.deployment()
	]);
	const enabled = features.modules.includes('polaris');
	const binding = permissions.can_manage ? await client.binding(scope) : null;
	const linked = binding ? !!binding.value.target : permissions.linked;
	const canLink = !!binding && enabled && permissions.can_link;
	const canProvision =
		!!binding && enabled && permissions.can_provision && permissions.provision_enabled && linked;
	const parent =
		canLink && !linked && scope.path
			? (
					await client.binding({
						catalog: scope.catalog,
						path: scope.path.split('.').slice(0, -1).join('.') || undefined
					})
				).value.target
			: null;
	return { permissions, enabled, binding, linked, canLink, canProvision, parent };
}

/** Local descriptions remain available when the provider cannot answer live reads. */
export async function hierarchyPage(event: RequestEvent) {
	const client = api(event);
	const target = scope(event);
	const { catalog, path } = target;
	const { view, name, request } = select(event.url, path);
	const page = { limit: BROWSE_PAGE_SIZE, cursor: cursorParam(event.url) };
	const state = await guarded(event, current(event, target));
	const { permissions, binding, linked, canLink, canProvision, parent } = state;
	const id = binding?.value.namespace_id ?? binding?.value.catalog_id;
	const sign = (action: Parameters<typeof signed>[1], subject?: string) =>
		binding && id ? signed(event, action, id, binding.tag, subject) : null;
	let unavailable = false;
	let changed = false;
	let rows: Page<NativeName> | null = null;
	let detail: NativeDetailOut | null = null;
	let requests: Page<ProvisionOut> | null = null;
	let selected: ProvisionOut | null = null;
	let descriptions: Page<ReturnType<typeof summary>> | null = null;
	if (view === 'local' && path) {
		const result = await guarded(event, client.namespaceAssets({ catalog, path }, page));
		descriptions = { items: result.items.map(summary), next_cursor: result.next_cursor };
	} else if (view === 'requests' && path) {
		if (!permissions.can_manage) error(403);
		if (linked) {
			if (request)
				selected = await guarded(event, client.provisionStatus({ catalog, path }, request));
			else requests = await guarded(event, client.provisionRequests({ catalog, path }, page));
		}
	} else if (
		view !== 'local' &&
		view !== 'requests' &&
		view !== 'link' &&
		permissions.native_enabled &&
		linked
	) {
		try {
			if (name) detail = await client.nativeDetail(target, view, name);
			else rows = await client.native(target, view, page);
		} catch (failure) {
			if (!(failure instanceof HuronApiError)) throw failure;
			if (failure.status === 409) changed = true;
			else if (failure.status >= 500) {
				degrade(event, failure);
				unavailable = true;
			} else failRead(event, failure);
		}
	}
	return {
		catalogName: catalog,
		path,
		view,
		permissions,
		enabled: state.enabled,
		linked,
		parent,
		binding: binding?.value ?? null,
		rows,
		detail,
		requests,
		selected,
		descriptions,
		changed,
		unavailable,
		link: canLink && (linked || !path || parent) ? sign(linked ? 'unlink' : 'link') : null,
		create: canProvision && !selected && path ? sign('provision') : null,
		revise:
			canProvision && selected && selected.observed !== 'conflict'
				? selected.state === 'pending'
					? sign('cancel', selected.id)
					: selected.state === 'blocked'
						? sign('retry', selected.id)
						: null
				: null,
		describe: path && linked ? sign('describe') : null
	};
}

type Operation = 'link' | 'unlink' | 'provision' | 'retry' | 'cancel' | 'describe';
function operation(action: Operation) {
	return (event: RequestEvent) =>
		saveAsset(event, action, async (form) => {
			const target = scope(event);
			const { catalog, path } = target;
			const client = api(event);
			const { canLink, canProvision, binding, parent, linked, permissions } = await guarded(
				event,
				current(event, target)
			);
			if (!binding) error(403);
			reviewed(form, binding.value.namespace_id ?? binding.value.catalog_id, binding.tag);
			if (action === 'link' || action === 'unlink') {
				if (!canLink) error(403);
				if (action === 'unlink' && form.confirm !== 'on')
					throw new Invalid('Confirm that you want to remove this local link.');
				if (action === 'link' && path && !parent)
					throw new Invalid('Link the parent before you link this namespace.');
				const body = parent
					? { ...parent, identity: form.identity, namespace: [...parent.namespace, form.component] }
					: {
							deployment: form.deployment,
							realm: form.realm,
							catalog: form.nativeCatalog,
							namespace: [],
							identity: form.identity
						};
				await client.changeBinding(target, form.tag, action === 'link' ? body : undefined);
				return event.url.pathname + '?view=link&saved=1';
			}
			if (!path || !linked) error(409);
			if (action === 'describe') {
				const metadata = parseJsonExactly(form.metadata);
				if (!isJsonObject(metadata)) throw new Invalid('Enter a JSON object for the metadata.');
				if (form.kind !== 'icechunk' && form.kind !== 'iceberg')
					throw new Invalid('Choose a repository or a table.');
				const asset = await client.describeNative(
					{ catalog, path },
					{
						namespace_id: form.id,
						revision: binding.value.revision,
						reference: form.reference,
						kind: form.kind,
						mapping_id: validID(form.mapping),
						level: form.level,
						metadata
					}
				);
				return base + '/assets/' + asset.id + '?saved=1';
			}
			if (!permissions.can_provision) error(403);
			if (!canProvision) error(409);
			if (action === 'provision') {
				if (form.kind !== 'icechunk' && form.kind !== 'namespace')
					throw new Invalid('Choose a namespace or an Icechunk repository.');
				const item = await client.provision({ catalog, path }, form.tag, {
					kind: form.kind,
					name: form.name
				});
				return event.url.pathname + '?view=requests&request=' + item.id + '&saved=1';
			}
			const item = await guarded(event, client.provisionStatus({ catalog, path }, form.subject));
			if (
				item.observed === 'conflict' ||
				item.state !== (action === 'retry' ? 'blocked' : 'pending')
			)
				error(409);
			await client.reviseProvision({ catalog, path }, form.tag, form.subject, action);
			return event.url.pathname + '?view=requests&request=' + form.subject + '&saved=1';
		});
}
export const actions = {
	link: operation('link'),
	unlink: operation('unlink'),
	provision: operation('provision'),
	retry: operation('retry'),
	cancel: operation('cancel'),
	describe: operation('describe')
};
