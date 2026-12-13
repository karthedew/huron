<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowLeft, Check } from '@lucide/svelte';
	import SchemaEditor from '$design/components/SchemaEditor.svelte';
	import SchemaPicker from '$design/components/SchemaPicker.svelte';
	import SchemaReview from '$design/components/SchemaReview.svelte';
	import Field from '$design/components/ui/Field.svelte';
	import { tasks, roleLabels } from '$lib/management';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const task = $derived(data.task);
	const info = $derived(tasks[task]);
	const values = $derived(form?.values ?? {});
	const title = $derived(data.latest ? 'New version' : info[0]);
	const outdated = $derived(!!form?.review && form.review.latest_id !== (data.latest?.id ?? null));
	const review = $derived(!outdated && form?.review ? form.review : null);
	const tooLarge = $derived(data.latest?.document === null);
	const target = $derived(
		[data.org, data.catalog, data.identifier || data.path].filter(Boolean).join(' / ') || 'Platform'
	);
	const back = $derived.by(() => {
		const { catalog, org, path, identifier } = data;
		if (identifier) {
			if (task === 'activate')
				return resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]', {
					catalog,
					identifier
				});
			if (task === 'metadata')
				return resolve(
					'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata',
					{ catalog, identifier }
				);
			return resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/schema', {
				catalog,
				identifier
			});
		}
		if (path)
			return resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]', {
				catalog,
				path
			});
		if (task === 'schema') {
			const scope = '?organization=' + encodeURIComponent(org);
			return data.latest
				? resolve('/(app)/schemas/[id=uuid]', { id: data.latest.id }) + (org ? scope : '')
				: resolve('/(app)/schemas') + scope;
		}
		if (task === 'assign')
			return resolve('/(app)/catalogs/[catalog=segment]/(overview)/schema', { catalog });
		if (task === 'access') {
			if (catalog)
				return resolve('/(app)/catalogs/[catalog=segment]/(overview)/access', { catalog });
			if (org) return resolve('/(app)/orgs/[org=segment]/access', { org });
			return resolve('/(app)/account');
		}
		if (catalog) return resolve('/(app)/catalogs/[catalog=segment]/(overview)', { catalog });
		if (org) return resolve('/(app)/orgs/[org=segment]', { org });
		return resolve('/(app)');
	});
	const blocked = $derived(task === 'activate' && data.problems > 0);
	let pending = $state(false);
</script>

<svelte:head><title>{pageTitle(title, target)}</title></svelte:head>
<div class="mx-auto w-full min-w-0 max-w-2xl py-1 md:py-5">
	<a class="inline-flex max-w-full items-center gap-2 text-sm wrap-anywhere" href={back}>
		<ArrowLeft size={16} class="shrink-0" />{target}{data.latest
			? ' / ' + data.latest.name + ' v' + data.latest.version
			: ''}
	</a>
	<header class="mt-4 mb-6 border-b border-app-line pb-5">
		<h1>{title}</h1>
		{#if review}
			<p class="mt-2 mb-0 text-sm leading-6 text-app-muted">
				Check the resolved rules before you publish.
			</p>
		{:else if data.latest}
			<p class="mt-2 mb-0 text-sm leading-6 wrap-anywhere text-app-muted">
				Prepare <strong class="text-app-fg">{data.latest.name} v{data.latest.version + 1}</strong>
				from the authored document of v{data.latest.version}. Choose inheritance separately.
			</p>
		{:else}
			<p class="mt-2 mb-0 text-sm leading-6 text-app-muted">{info[2]}</p>
		{/if}
	</header>
	<form
		method="post"
		action={'?/save&' + data.query}
		class="space-y-5"
		onsubmit={(event) => {
			if (pending) event.preventDefault();
			pending = true;
		}}
	>
		<input type="hidden" name="csrf" value={data.csrf} />
		<input type="hidden" name="id" value={data.id} />
		<input type="hidden" name="tag" value={data.tag} />
		{#if form?.message || outdated}
			<p role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
				{form?.message || 'The latest version changed. Review your edits against the new version.'}
			</p>
		{/if}
		{#if task === 'schema'}
			{#if tooLarge}
				<p role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
					The authored document exceeds the editor limit of 65,536 characters. Use the CLI to
					publish a new version.
				</p>
			{:else if review && form}
				<SchemaReview
					{review}
					org={data.org}
					options={data.options}
					{values}
					confirmation={form.confirmation}
				/>
			{:else}
				<SchemaEditor
					latest={data.latest}
					options={data.options}
					more={data.more}
					platform={!data.org}
					{values}
					conflict={outdated || !!form?.message}
				/>
			{/if}
		{:else if ['organization', 'catalog', 'namespace', 'collection'].includes(task)}
			<Field
				name="name"
				label="Identifier"
				value={values.name}
				required
				max={63}
				hint="Use lowercase letters, numbers, hyphens or underscores. Start with a letter or number."
			/>
		{/if}
		{#if task === 'catalog' || task === 'organization'}
			<Field
				name="display"
				label="Display name"
				value={values.display}
				hint="Leave blank to show the identifier."
			/>
			<Field name="description" label="Description" value={values.description} multiline />
		{:else if task === 'namespace' || task === 'policy'}
			{#if task === 'policy'}
				<p class="text-sm text-app-muted">
					This namespace contains {data.children} child namespaces and {data.collections} collections.
				</p>
			{/if}
			<label class="flex items-start gap-3 rounded-card border border-app-line p-4 text-sm">
				<input
					type="checkbox"
					class="mt-1"
					name="allowed"
					checked={form ? !!values.allowed : task === 'policy' && data.allowed}
					disabled={data.collections > 0}
				/>
				<span
					><strong class="block">Allow collections</strong>
					<span class="mt-1 block text-app-muted"
						>{data.collections
							? 'This setting must stay on while this namespace contains collections.'
							: 'Contributors can create collections directly in this namespace.'}</span
					>
				</span>
			</label>
			{#if data.collections > 0}<input type="hidden" name="allowed" value="on" />{/if}
		{:else if task === 'collection'}
			<Field
				name="title"
				label="Title"
				value={values.title}
				hint="Use a title people will recognize in search results."
			/>
		{:else if task === 'activate' && blocked}
			<p class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
				Resolve {data.problems} validation {data.problems === 1 ? 'issue' : 'issues'} before activation.
				<a
					href={resolve(
						'/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]/metadata',
						{ catalog: data.catalog, identifier: data.identifier }
					)}>Check metadata</a
				>
			</p>
		{:else if task === 'access'}
			<div class="grid gap-4 sm:grid-cols-2">
				<label class="block text-sm font-medium"
					>Change
					<select class="form-control mt-1.5" name="change"
						><option value="grant">Grant access</option><option
							value="revoke"
							selected={values.change === 'revoke'}>Revoke access</option
						></select
					>
				</label>
				<label class="block text-sm font-medium"
					>Role
					<select class="form-control mt-1.5" name="role">
						{#each data.roles as role (role)}<option
								value={role}
								selected={role === (values.role ?? data.roles.at(-1))}>{roleLabels[role]}</option
							>{/each}
					</select>
				</label>
			</div>
			<label class="block text-sm font-medium"
				>Assignment type
				<select name="source" class="form-control mt-1.5">
					{#each data.sources as source (source)}<option
							value={source}
							selected={source === (values.source ?? data.sources[0])}
							>{source === 'group' ? 'Group' : 'Huron account'}</option
						>{/each}
				</select>
			</label>
			<Field
				name="subject"
				label={data.sources.length > 1
					? 'Account ID or group name'
					: data.sources[0] === 'user'
						? 'Account ID'
						: 'Group name'}
				value={values.subject}
				required
				hint={data.sources.includes('user')
					? 'Find the account UUID on the user’s Account page.'
					: 'Enter the exact group name from the identity provider.'}
			/>
			<p class="text-sm text-app-muted">
				{data.catalog
					? 'Applies to every namespace and collection in this catalog.'
					: data.org
						? 'Applies across all catalogs in this organization.'
						: 'Datalake admins control all organizations.'} File permissions are managed separately.
			</p>
		{/if}
		{#if task === 'assign' || task === 'pin'}
			{#if form?.preview}
				<input type="hidden" name="schema" value={values.schema} />
				<input type="hidden" name="confirmation" value={form.confirmation} />
				<section class="rounded-card border border-app-line p-4 text-sm" aria-labelledby="impact">
					<h2 class="m-0 border-none p-0 text-base" id="impact">
						Impact of {data.options.find((o) => o.id === values.schema)?.label ?? values.schema}
					</h2>
					<dl class="mt-4 grid grid-cols-3 gap-3">
						{#each [['Changed', form.preview.changed], ['Active', form.preview.active], ['Incomplete', form.preview.incomplete]] as row (row[0])}
							<div>
								<dt class="text-xs text-app-muted">{row[0]}</dt>
								<dd class="m-0 text-xl font-medium">{row[1]}</dd>
							</div>
						{/each}
					</dl>
					<p class="mb-0 text-app-muted">
						Counts exclude drafts. Huron checks the latest metadata when you assign this version.
					</p>
				</section>
			{:else}
				<SchemaPicker
					{task}
					options={data.options}
					more={data.more}
					current={data.currentSchema}
					selected={values.schema ?? (task === 'pin' ? data.currentSchema : '')}
				/>
			{/if}
		{/if}
		{#if task === 'metadata' || task === 'override'}
			<div class="[&_textarea]:font-mono">
				<Field
					name="document"
					label={task === 'metadata' ? 'Fields to change (JSON)' : 'Schema document (JSON)'}
					multiline
					rows={10}
					value={values.document ?? data.override}
					required={task !== 'override'}
					placeholder={task === 'metadata'
						? '{"instrument": "SWEAP"}'
						: '{"type": "object", "properties": {}}'}
				/>
			</div>
		{/if}
		<div class="flex flex-wrap items-center justify-end gap-3 border-t border-app-line pt-4">
			<a class="action" href={back}>Cancel</a>
			{#if review}
				<button type="submit" class="action" name="edit" value="yes">Edit schema</button>
			{/if}
			{#if !blocked && !tooLarge}<button type="submit" class="action action-primary"
					><Check size={15} />{review
						? 'Publish version'
						: form?.preview
							? 'Assign schema'
							: info[1]}</button
				>{/if}
		</div>
	</form>
</div>
