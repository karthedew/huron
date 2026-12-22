<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { Boxes, Database, FolderOpen, ChevronRight } from '@lucide/svelte';
	import type { HierarchyPage } from '$lib/server/hierarchy';
	import type { Draft } from '$lib/server/asset-forms';
	import AssetForm from './AssetForm.svelte';
	import Field from './ui/Field.svelte';
	import Pager from './Pager.svelte';
	import PageExpiredNotice from './PageExpiredNotice.svelte';
	import SectionNav from './SectionNav.svelte';
	import Badge from './Badge.svelte';
	import CopyText from './CopyText.svelte';

	let { data, form }: { data: HierarchyPage; form: Draft | null } = $props();
	const labels = {
		namespace: 'Namespaces',
		icechunk: 'Icechunk',
		iceberg: 'Iceberg',
		local: 'Descriptions',
		requests: 'Requests',
		link: 'Link'
	};
	const icons = {
		local: FolderOpen,
		namespace: FolderOpen,
		icechunk: Boxes,
		iceberg: Database,
		collection: FolderOpen
	};
	const view = $derived(data.view);
	const route = $derived(
		data.path
			? resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]/assets', {
					catalog: data.catalogName,
					path: data.path
				})
			: resolve('/(app)/catalogs/[catalog=segment]/(overview)/assets', {
					catalog: data.catalogName
				})
	);
	const tabs = $derived.by(() => {
		const sections: (keyof typeof labels)[] = data.path
			? ['local', 'namespace', 'icechunk', 'iceberg']
			: ['namespace'];
		if (data.permissions.can_manage) {
			if (data.path) sections.push('requests');
			sections.push('link');
		}
		return sections.map((key) => ({
			label: labels[key],
			href: route + '?view=' + key,
			current: view === key
		}));
	});
	const target = $derived(data.binding?.target);
	const row = $derived(data.selected);
	const detail = $derived(data.detail);
	const detailFields = $derived([
		['Table UUID', detail?.table_uuid],
		['Format version', detail?.format_version],
		['Schema ID', detail?.current_schema_id],
		['Snapshot ID', detail?.current_snapshot_id],
		['Updated at (ms)', detail?.last_updated_ms]
	]);
	const states = {
		pending: 'Waiting for dispatch.',
		dispatched: 'Dispatched. Check again for the result.',
		applied: 'Registration confirmed.',
		cancelled: 'Cancelled before dispatch.',
		blocked: 'A reviewer must check this request.'
	};
</script>

<div class="space-y-5 wrap-anywhere">
	<div class="border-b border-app-line">
		<dl class="m-0 flex flex-wrap gap-x-8 gap-y-4 text-sm">
			{#each [['Polaris', data.enabled ? 'Enabled' : 'Disabled'], ['Your access', data.permissions.can_manage ? 'Manage' : 'Browse'], ['Link status', data.linked ? 'Linked · unverified' : 'Unbound']] as [name, status] (name)}
				<div>
					<dt class="mb-1 text-xs text-app-muted">{name}</dt>
					<dd class="m-0 font-semibold">{status}</dd>
				</div>
			{/each}
		</dl>
		<SectionNav label="Assets" sections={tabs} />
	</div>
	<PageExpiredNotice />
	{#if data.enabled && !data.path && view === 'namespace'}
		<p class="text-sm text-app-muted">
			Open a linked namespace from the
			<a
				class="underline"
				href={resolve('/(app)/catalogs/[catalog=segment]/(overview)', {
					catalog: data.catalogName
				})}>catalog overview</a
			>. Under <strong>Assets</strong>, choose <strong>Icechunk</strong> or
			<strong>Iceberg</strong>.
		</p>
	{/if}
	{#if page.url.searchParams.get('saved') === '1'}<p
			role="status"
			class="text-sm font-semibold text-app-success"
		>
			Changes saved.
		</p>{/if}
	{#if form && ![data.revise, data.create, data.describe, data.link].some((f) => f?.action === form.action)}
		<div role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-4">
			<p>{form.message}</p>
			<h3>Your changes</h3>
			{#each Object.entries(form.values) as [key, value] (key)}{#if value}<p class="text-sm">
						<strong>{key}</strong>
						{value}
					</p>{/if}{/each}
		</div>
	{/if}
	{#if view === 'local' && data.descriptions}
		<section>
			<h2>Local descriptions</h2>
			<p class="text-sm text-app-muted">
				Each description records metadata at one revision. Open a collection to capture its
				metadata.
			</p>
			{#if data.descriptions.items.length}
				<ul class="m-0 list-none divide-y divide-app-line rounded-md border border-app-line p-0">
					{#each data.descriptions.items as item (item.id)}
						{@const Icon = icons[item.kind]}
						<li>
							<a
								class="flex items-center gap-3 px-4 py-3 text-sm no-underline hover:bg-app-code"
								href={resolve('/(app)/assets/[id=uuid]', { id: item.id })}
							>
								<Icon size={18} class="shrink-0" aria-hidden="true" />
								<span class="min-w-0 flex-1"
									><strong class="block">{item.title ?? item.reference}</strong><span
										class="text-xs text-app-muted"
										>{item.kind === 'collection' ? 'Collection' : labels[item.kind]} · {item.level}</span
									></span
								>
								<ChevronRight size={16} class="shrink-0" aria-hidden="true" />
							</a>
						</li>
					{/each}
				</ul>
				<Pager label="Description pages" next={data.descriptions.next_cursor} />
			{:else}<p class="text-sm">No descriptions in this namespace.</p>{/if}
		</section>
		{#if data.describe}
			<details open={form?.action === 'describe'} class="rounded-md border border-app-line p-4">
				<summary class="cursor-pointer text-sm font-semibold text-brand-strong"
					>Describe a repository or table</summary
				>
				<p class="text-sm">
					Huron records this description locally. It does not check the native data. Use mapping IDs
					from <a href={resolve('/(app)/schemas')}>Schemas</a>.
				</p>
				<AssetForm signed={data.describe} {form} label="Save description" query="&view=local">
					{#snippet children(values)}
						<label class="block text-sm font-medium"
							>Format
							<select name="kind" class="form-control mt-1"
								><option value="icechunk">Icechunk repository</option><option
									value="iceberg"
									selected={values.kind === 'iceberg'}>Iceberg table</option
								></select
							></label
						>
						<Field
							name="reference"
							label="Native reference"
							max={256}
							value={values.reference}
							required
							hint="Enter a stable ID. Start with a letter or number."
						/>
						<Field name="level" label="Processing level" max={128} value={values.level} required />
						<Field name="mapping" label="Mapping ID" max={36} value={values.mapping} required />
						<Field
							name="metadata"
							label="Metadata (JSON object)"
							value={values.metadata}
							required
							multiline
							rows={5}
						/>
					{/snippet}
				</AssetForm>
			</details>
		{:else if data.permissions.can_manage && !data.linked}<p class="text-sm text-app-muted">
				Link this namespace to describe Icechunk repositories and Iceberg tables.
			</p>{/if}
	{:else if view === 'link'}
		<h2>Polaris link</h2>
		{#if data.binding}
			<p class="text-sm text-app-muted">
				Revision {data.binding.revision}. A link records an expected identity. Access requires
				separate approval.
			</p>
			{#if target}
				<dl class="grid gap-3 text-sm sm:grid-cols-2">
					{#each [['Deployment', target.deployment], ['Realm', target.realm], ['Catalog', target.catalog], ['Identity', target.identity]] as [label, value] (label)}
						<div>
							<dt class="text-app-muted">{label}</dt>
							<dd class="m-0 whitespace-pre-wrap">{value}</dd>
						</div>
					{/each}
					{#if target.namespace.length}<div>
							<dt class="text-app-muted">Namespace components</dt>
							<dd class="m-0">
								<ol class="m-0 pl-5">
									{#each target.namespace as component, index (index)}<li
											class="whitespace-pre-wrap"
										>
											{component}
										</li>{/each}
								</ol>
							</dd>
						</div>{/if}
				</dl>
			{/if}
			{#if !data.enabled}<p>Polaris links are disabled for this deployment.</p>
			{:else if data.link}
				{#if data.linked}<p class="text-sm">
						Removing this link hides its native descriptions and relationships. The registration and
						data stay in Polaris.
					</p>
				{:else if data.parent}<p class="text-sm">
						Add a direct child of <strong
							>{JSON.stringify([data.parent.catalog, ...data.parent.namespace])}</strong
						>. Dots are part of the name.
					</p>{/if}
				<AssetForm
					signed={data.link}
					{form}
					label={data.linked ? 'Remove link' : 'Save link'}
					query="&view=link"
				>
					{#snippet children(values)}
						{#if data.linked}
							<label class="flex items-start gap-2 text-sm"
								><input type="checkbox" name="confirm" required class="mt-1" />Remove the local link
								at revision {data.binding?.revision}.</label
							>
						{:else}
							{#if data.path}
								<Field
									name="component"
									label="Native namespace name"
									max={1024}
									value={values.component}
									required
								/>
							{:else}
								<Field
									name="deployment"
									label="Deployment"
									max={64}
									value={values.deployment}
									required
								/>
								<Field name="realm" label="Realm" max={64} value={values.realm} required />
								<Field
									name="nativeCatalog"
									label="Native catalog name"
									max={1024}
									value={values.nativeCatalog}
									required
								/>
							{/if}
							<Field
								name="identity"
								label="Registration identity"
								hint="Enter the expected ID exactly, including leading zeros."
								max={128}
								value={values.identity}
								required
							/>
						{/if}
					{/snippet}
				</AssetForm>
			{:else if data.path && !data.parent && data.permissions.can_link}<p>Link the parent first.</p>
			{:else}<p>You cannot change this link.</p>{/if}
		{:else}<p>Only catalog administrators can manage links.</p>{/if}
	{:else if view === 'requests'}
		{#if row}
			<a class="text-sm" href={route + '?view=requests'}>Back to requests</a>
			<h2>{row.name}</h2>
			<Badge tone={row.state === 'blocked' ? 'warn' : 'neutral'}>{row.state}</Badge>
			<p>
				{row.observed === 'conflict'
					? 'The registration conflicts with this request. Ask an operator for a review.'
					: states[row.state]}
			</p>
			<dl class="grid gap-3 text-sm">
				<div>
					<dt class="text-app-muted">Request ID</dt>
					<dd class="m-0"><CopyText label="Request ID" value={row.id} /></dd>
				</div>
				<div>
					<dt class="text-app-muted">Registration</dt>
					<dd class="m-0">
						{row.kind === 'namespace' ? 'Namespace' : 'Icechunk'} · Link revision {row.revision}
					</dd>
				</div>
				<div>
					<dt class="text-app-muted">Last observation</dt>
					<dd class="m-0">{row.observed}</dd>
				</div>
			</dl>
			{#if row.kind === 'icechunk' && row.state === 'applied'}<p class="text-sm">
					Use an authorized tool to initialize the repository.
				</p>{/if}
			{#if data.revise}
				{#if data.revise.action === 'retry'}<p class="text-sm">
						A retry checks the registration again. It cannot create a second registration.
					</p>{/if}
				<AssetForm
					signed={data.revise}
					{form}
					label={data.revise.action === 'retry' ? 'Retry inspection' : 'Cancel request'}
					query={'&view=requests&request=' + row.id}
				/>
			{/if}
			<a data-sveltekit-reload href={route + '?view=requests&request=' + row.id} class="text-sm"
				>Refresh status</a
			>
		{:else}
			<h2>Registration requests</h2>
			{#if !data.linked}<p>Link this namespace to inspect its requests.</p>
			{:else if data.requests}
				{#if data.requests.items.length}
					<ul class="m-0 list-none divide-y divide-app-line rounded-md border border-app-line p-0">
						{#each data.requests.items as item (item.id)}
							<li>
								<a
									class="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm"
									href={route + '?view=requests&request=' + item.id}
									><span>{item.name} · {item.kind === 'namespace' ? 'Namespace' : 'Icechunk'}</span
									><Badge tone={item.state === 'blocked' ? 'warn' : 'neutral'}>{item.state}</Badge
									></a
								>
							</li>
						{/each}
					</ul>
					<Pager label="Request pages" next={data.requests.next_cursor} />
				{:else}<p class="text-sm">No requests for this link.</p>{/if}
			{/if}
			{#if data.create}
				<h3 class="pt-5">Request registration</h3>
				<p class="text-sm">
					A worker checks this request. An authorized tool must initialize an Icechunk repository
					after registration.
				</p>
				<AssetForm signed={data.create} {form} label="Submit request" query="&view=requests">
					{#snippet children(values)}
						<label class="block text-sm font-medium"
							>Registration type
							<select class="form-control mt-1" name="kind"
								><option value="namespace">Namespace</option><option
									value="icechunk"
									selected={values.kind === 'icechunk'}>Icechunk repository</option
								></select
							></label
						>
						<Field name="name" label="Native name" max={1024} required value={values.name} />
					{/snippet}
				</AssetForm>
			{:else if !data.permissions.provision_enabled}<p>
					Registration requests are disabled for this deployment.
				</p>{:else if !data.permissions.can_provision}<p>You cannot request a registration.</p>{/if}
		{/if}
	{:else if detail}
		<a href={route + '?view=' + view} class="text-sm">Back to {labels[view]}</a>
		<h2 class="whitespace-pre-wrap">{detail.name}</h2>
		<p class="text-sm text-app-muted">{labels[view]} · Live Polaris metadata</p>
		<dl class="grid gap-4 text-sm sm:grid-cols-2">
			{#each detailFields as [label, value] (label)}
				{#if value != null}<div>
						<dt class="text-app-muted">{label}</dt>
						<dd class="m-0 font-mono">{value}</dd>
					</div>{/if}
			{/each}
		</dl>
	{:else}
		<h2>
			{view === 'namespace'
				? 'Native namespaces'
				: view === 'iceberg'
					? 'Iceberg tables'
					: 'Icechunk repositories'}
		</h2>
		{#if !data.permissions.native_enabled}<p>Live metadata is disabled for this deployment.</p>
		{:else if !data.linked}<p>This {data.path ? 'namespace' : 'catalog'} has no Polaris link.</p>
		{:else if data.unavailable || data.changed}
			<p role="alert">
				{data.changed
					? 'The link changed. Check the current link before browsing again.'
					: 'Live metadata is unavailable. Local descriptions remain available.'}
			</p>
			<a href={route + '?view=' + view} data-sveltekit-reload>Try again</a>
		{:else if data.rows}
			{#if data.rows.items.length}
				<ul class="m-0 list-none divide-y divide-app-line rounded-md border border-app-line p-0">
					{#each data.rows.items as item (item.name)}
						{@const Icon = icons[view]}
						<li>
							<a
								class="flex items-center gap-3 px-4 py-3 text-sm no-underline hover:bg-app-code"
								href={route + '?' + new URLSearchParams({ view, name: item.name })}
								><Icon size={18} class="shrink-0" aria-hidden="true" /><span
									class="min-w-0 flex-1 whitespace-pre-wrap">{item.name}</span
								><ChevronRight size={16} class="shrink-0" aria-hidden="true" /></a
							>
						</li>
					{/each}
				</ul>
				<Pager label="Native pages" next={data.rows.next_cursor} />
			{:else}<p>No visible entries for this link.</p>{/if}
		{/if}
	{/if}
</div>
