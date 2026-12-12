<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowLeft, Check } from '@lucide/svelte';
	import SchemaTable from '$design/components/SchemaTable.svelte';
	import Field from '$design/components/ui/Field.svelte';
	import { tasks, roleLabels } from '$lib/management';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const task = $derived(data.task);
	const info = $derived(tasks[task]);
	const values = $derived(form?.values ?? {});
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
		if (task === 'schema')
			return resolve('/(app)/schemas') + (org ? '?organization=' + encodeURIComponent(org) : '');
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

<svelte:head><title>{pageTitle(info[0], target)}</title></svelte:head>
<div class="mx-auto w-full max-w-2xl py-1 md:py-5">
	<a class="inline-flex max-w-full items-center gap-2 text-sm wrap-anywhere" href={back}>
		<ArrowLeft size={16} class="shrink-0" />{target}
	</a>
	<header class="mt-4 mb-6 border-b border-app-line pb-5">
		<h1>{info[0]}</h1>
		<p class="mt-2 mb-0 text-sm leading-6 text-app-muted">{info[2]}</p>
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
		{#if form?.message}
			<p role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
				{form.message}
			</p>
		{/if}
		{#if ['organization', 'catalog', 'namespace', 'collection', 'schema'].includes(task)}
			<Field
				name="name"
				label={task === 'schema' ? 'Schema name' : 'Identifier'}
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
		{#if ['schema', 'assign', 'pin'].includes(task)}
			{@const parent = task === 'schema'}
			{@const key = parent ? 'parent' : 'schema'}
			{@const selected =
				values[key] ??
				(task === 'pin'
					? data.currentSchema
					: parent
						? (data.options.find((o) => o.base)?.id ?? '')
						: '')}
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
				<label class="block text-sm font-medium"
					>{parent ? 'Parent schema' : 'Schema version'}
					<select
						class="form-control mt-1.5"
						name={key}
						required={task === 'assign' || (parent && !!data.org)}
					>
						<option value="" selected={!selected}
							>{parent
								? data.org
									? 'Choose a parent'
									: 'No parent (huron-base only)'
								: task === 'pin'
									? 'Follow catalog schema'
									: 'Choose a version'}</option
						>
						{#each data.options as option (option.id)}
							<option value={option.id} selected={selected === option.id}
								>{option.label}{option.id === data.currentSchema ? ' (current)' : ''}</option
							>
						{/each}
					</select>
				</label>
				{#if data.more}<p class="text-xs text-app-muted">
						Showing the first 50 versions per source. Use the CLI for other versions.
					</p>{/if}
			{/if}
		{/if}
		{#if task === 'schema' || task === 'metadata' || task === 'override'}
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
		{#if form?.validation}
			<section class="rounded-card border border-app-line p-4">
				<h2 class="mt-0 text-base">Resolved preview</h2>
				<p class="mb-4 text-sm text-app-muted" role="status">
					Validation passed. This version has not been published.
				</p>
				<SchemaTable label="Preview fields" schema={form.validation} />
			</section>
		{/if}
		<div class="flex flex-wrap items-center justify-end gap-3 border-t border-app-line pt-4">
			<a class="action" href={back}>Cancel</a>
			{#if task === 'schema'}<button type="submit" class="action" name="validate" value="yes"
					>Validate</button
				>{/if}
			{#if !blocked}<button type="submit" class="action action-primary"
					><Check size={15} />{form?.preview ? 'Assign schema' : info[1]}</button
				>{/if}
		</div>
	</form>
</div>
