<script module lang="ts">
	import type { AwaitedActions, SubmitFunction } from '@sveltejs/kit';
	import type { managementView, applyManagement } from '$lib/server/management';

	export type ManagementData = Awaited<ReturnType<typeof managementView>>;
	export type ManagementResult = AwaitedActions<{ save: typeof applyManagement }>;
</script>

<script lang="ts">
	import { resolve } from '$app/paths';
	import { Check, CircleCheck } from '@lucide/svelte';
	import SchemaEditor from './SchemaEditor.svelte';
	import SchemaPicker from './SchemaPicker.svelte';
	import SchemaReview from './SchemaReview.svelte';
	import Field from './ui/Field.svelte';
	import { countLabel } from '$lib/format';
	import { tasks, roleLabels } from '$lib/management';
	import { modalForm } from './modal-form';

	interface Props {
		data: ManagementData;
		form: ManagementResult | null;
		back: string;
		oncancel?: () => void;
		onsave?: SubmitFunction;
		saving?: boolean;
	}

	let { data, form, back, oncancel, onsave, saving = false }: Props = $props();
	const task = $derived(data.task);
	const info = $derived(tasks[task]);
	const values = $derived(form?.values ?? {});
	const outdated = $derived(!!form?.review && form.review.latest_id !== (data.latest?.id ?? null));
	const review = $derived(!outdated && form?.review ? form.review : null);
	let validated = $derived(!!form?.validated);
	const tooLarge = $derived(data.latest?.document === null);
	const policyLocked = $derived(task === 'policy' && data.collections > 0);
	const blocked = $derived(task === 'activate' && data.problems > 0);
	const action = $derived(
		(oncancel ? resolve('/(app)/manage/[task=segment]', { task }) : '') + '?/save&' + data.query
	);

	let pending = $state(false);
</script>

<form
	method="post"
	{action}
	class="space-y-5"
	use:modalForm={onsave}
	oninput={() => (validated = false)}
	onsubmit={(event) => {
		if (oncancel) return;
		if (pending) event.preventDefault();
		pending = true;
	}}
>
	<input type="hidden" name="csrf" value={data.csrf} />
	<input type="hidden" name="id" value={data.id} />
	<input type="hidden" name="tag" value={data.tag} />
	{#if form?.message || outdated}
		<div role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
			{form?.message || 'The latest version changed. Review your edits against the new version.'}
			{#if form?.problems?.length}
				<ul class="mt-2 mb-0 grid list-none gap-2 p-0">
					{#each form.problems as problem, index (index)}
						<li class="wrap-anywhere">
							<code class="mr-1 font-semibold">{problem.path}</code>
							{problem.message}
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	{:else if validated}
		<p
			role="status"
			class="flex items-start gap-2 rounded-md border border-app-note-line bg-app-note p-3 text-sm"
		>
			<CircleCheck size={16} class="mt-0.5 shrink-0 text-app-success" />
			Schema is valid. Review the version before you publish it.
		</p>
	{/if}
	{#if task === 'schema'}
		{#if tooLarge}
			<p role="alert" class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm">
				The authored document exceeds the editor limit of 65,536 characters. Use the CLI to publish
				a new version.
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
				conflict={outdated || (!!form?.message && !form.problems)}
				invalid={!!form?.problems?.length}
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
	{#if (task === 'catalog' || task === 'namespace') && (data.polaris || data.files)}
		<label class="block text-sm font-medium"
			>Backend
			<select name="backend" class="form-control mt-1.5" aria-describedby="backend-hint">
				<option value="inherit">Inherit from parent</option>
				{#if data.files}<option value="filesystem" selected={values.backend === 'filesystem'}
						>Require a filesystem directory</option
					>{/if}
				{#if data.polaris}<option value="polaris" selected={values.backend === 'polaris'}
						>Polaris</option
					>{/if}
			</select></label
		>
		<p id="backend-hint" class="text-xs text-app-muted">
			Inheritance uses the parent directory when available.
			{#if data.polaris}Polaris skips directory creation. Add a link separately in Assets.{/if}
		</p>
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
				This namespace contains {countLabel(data.children, 'child namespace')} and
				{countLabel(data.collections, 'collection')}.
			</p>
		{/if}
		<label class="flex items-start gap-3 rounded-card border border-app-line p-4 text-sm">
			<input
				type="checkbox"
				class="mt-1"
				name="allowed"
				checked={policyLocked || (form ? !!values.allowed : task === 'policy' && data.allowed)}
				disabled={policyLocked}
			/>
			<span
				><strong class="block">Allow collections</strong>
				<span class="mt-1 block text-app-muted"
					>{policyLocked
						? 'This setting must stay on while this namespace contains collections.'
						: 'Contributors can create collections directly in this namespace.'}</span
				>
			</span>
		</label>
		{#if policyLocked}<input type="hidden" name="allowed" value="on" />{/if}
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
						>{source === 'group' ? 'Group' : 'Account'}</option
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
					: 'Platform admins control all organizations.'} File permissions are managed separately.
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
					Counts exclude drafts. The service checks the latest metadata when you assign this
					version.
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
		{#if oncancel}
			<button type="button" disabled={saving} onclick={oncancel} class="action">Cancel</button>
		{:else}
			<a class="action" href={back}>Cancel</a>
		{/if}
		{#if review}
			<button type="submit" disabled={saving} class="action" name="edit" value="yes"
				>Edit schema</button
			>
		{:else if task === 'schema' && !tooLarge}
			<button type="submit" class="action" name="validate" value="yes">
				<CircleCheck size={15} aria-hidden="true" />Validate schema
			</button>
		{/if}
		{#if !blocked && !tooLarge}<button type="submit" disabled={saving} class="action action-primary"
				><Check size={15} />{review
					? 'Publish version'
					: form?.preview
						? 'Assign schema'
						: info[1]}</button
			>{/if}
	</div>
</form>
