<script lang="ts">
	import { resolve } from '$app/paths';
	import { ChevronLeft, Folder, File, Download, HardDrive } from '@lucide/svelte';
	import CopyText from '$design/components/CopyText.svelte';
	import Pager from '$design/components/Pager.svelte';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const op = $derived(data.operation);
	const route = $derived(resolve('/(app)/storage/[id=uuid]', { id: data.id }));
	const origin = $derived.by(() => {
		const [org, catalog, ...rest] = op?.path.split('/') ?? [data.organization ?? ''];
		if (op?.kind === 'collection')
			return resolve('/(app)/catalogs/[catalog=segment]/collections/[identifier=dotted]', {
				catalog,
				identifier: rest.join('.')
			});
		if (op?.kind === 'namespace')
			return resolve('/(app)/catalogs/[catalog=segment]/namespaces/[path=dotted]', {
				catalog,
				path: rest.join('.')
			});
		if (op?.kind === 'catalog')
			return resolve('/(app)/catalogs/[catalog=segment]/(overview)', { catalog });
		return resolve('/(app)/orgs/[org=segment]', { org });
	});
	let saving = $state(false);
	const label = $derived(data.files ? 'Files' : 'Storage');
</script>

<svelte:head><title>{pageTitle(label, data.organization ?? '')}</title></svelte:head>
<div class="mx-auto w-full max-w-4xl">
	<a href={origin} class="inline-flex items-center gap-1 text-sm wrap-anywhere">
		<ChevronLeft class="shrink-0" size={16} />{op?.path.split('/').join(' / ') ?? data.organization}
	</a>
	<header
		class="mt-5 mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-app-line pb-4"
	>
		<h1 class="flex items-center gap-2"><HardDrive size={22} class="text-app-muted" />{label}</h1>
		{#if op}<span class="rounded-md bg-brand-soft px-3 py-1 text-sm font-medium capitalize"
				>{op.state}</span
			>{/if}
	</header>
	{#if form?.message}<p
			role="alert"
			class="rounded-md border border-app-warn-line bg-app-warn p-3 text-sm"
		>
			{form.message}
		</p>{/if}
	{#if op}
		{#if data.writer && op.kind === 'collection'}
			<div class="mb-5 rounded-card border border-app-line p-4 text-sm">
				<h2 class="m-0 border-0 p-0 text-sm">Contributor access</h2>
				<p class="my-2 wrap-anywhere">
					Members of <strong>{op.writer_group}</strong> can write on the approved NFS mount once this
					directory is ready. This includes drafts.
				</p>
				{#if op.state === 'ready'}<CopyText label="relative path" value={op.path} />{/if}
			</div>
		{/if}
		{#if op.state === 'pending'}
			<p>The storage service is preparing the directory. Refresh to check its status.</p>
			<a class="action" href={route} data-sveltekit-reload>Refresh status</a>
		{:else if op.state === 'blocked'}
			<p>
				The storage service could not verify this directory. Give the storage administrator the
				reference below.
			</p>
			<CopyText label="operation ID" value={op.id} />
		{:else if !data.files}
			<p>
				The directory is ready. You can create children according to the catalog and namespace
				permissions.
			</p>
		{/if}
	{:else}
		<h2 class="border-0 text-base">Connect an NFS profile</h2>
		{#if data.org?.catalog_count === 0}
			<p class="text-sm text-app-muted">
				Choose the approved export for this organization. This binding is permanent and reserves the
				organization directory.
			</p>
		{/if}
	{/if}
	{#if (!op && data.profiles.length && data.org?.catalog_count === 0) || (op?.state === 'blocked' && data.canRetry)}
		<form
			class="mt-5 max-w-md space-y-4"
			method="POST"
			action={'?/' + (op ? 'retry' : 'bind') + (data.org ? '&org=' + data.org.name : '')}
			onsubmit={(e) => {
				if (saving) e.preventDefault();
				saving = true;
			}}
		>
			<input type="hidden" name="id" value={data.id} /><input
				type="hidden"
				name="org"
				value={data.org?.name ?? '-'}
			/>
			<input type="hidden" name="csrf" value={data.csrf} />
			{#if !op}<label class="grid gap-1.5 text-sm font-medium"
					>Storage profile
					<select class="form-control" name="profile" required>
						<option value="">Choose a profile</option>
						{#each data.profiles as profile (profile)}<option value={profile}>{profile}</option
							>{/each}
					</select>
				</label>{/if}
			<button class="action action-primary" type="submit" aria-disabled={saving}
				>{op ? 'Retry verification' : 'Bind profile'}</button
			>
		</form>
	{:else if !op && data.org?.catalog_count === 0}
		<p>Ask your operator to configure a storage profile.</p>
	{:else if !op}<p>
			Only an empty organization can use a new profile. Existing data requires a separate migration.
		</p>{/if}
	{#if data.files}
		<nav aria-label="Folder path" class="flex flex-wrap gap-2 text-sm">
			<a href={route}>Collection</a>
			{#each data.path ? data.path.split('/') : [] as part, index (index)}
				<span>/</span><a
					class="wrap-anywhere"
					href={route +
						'?path=' +
						encodeURIComponent(
							data.path
								.split('/')
								.slice(0, index + 1)
								.join('/')
						)}>{part}</a
				>
			{/each}
		</nav>
		<p class="mt-2 text-xs text-app-muted">
			Live directory. Files can change during a copy. Ask the file owner to grant group read access
			for unavailable items.
		</p>
		<ul class="m-0 list-none divide-y divide-app-line p-0 text-sm">
			{#each data.files.items as item (item.name)}
				{@const path = encodeURIComponent(data.path ? data.path + '/' + item.name : item.name)}
				<li class="flex min-w-0 items-center gap-3 py-3">
					{#if item.directory}<Folder class="shrink-0 text-brand" size={18} />{:else}<File
							class="shrink-0 text-app-muted"
							size={18}
						/>{/if}
					{#if !item.readable}<span class="grow wrap-anywhere">{item.name}</span><span
							class="text-xs text-app-muted">Unavailable</span
						>
					{:else if item.directory}<a class="grow wrap-anywhere" href={route + '?path=' + path}
							>{item.name}</a
						>
					{:else}
						<a
							class="flex min-w-0 grow items-center justify-between gap-3 wrap-anywhere"
							data-sveltekit-reload
							download
							href={resolve('/(app)/storage/[id=uuid]/download', { id: data.id }) + '?path=' + path}
							>{item.name}<Download size={16} aria-label="Download" class="shrink-0" /></a
						>
						<span class="shrink-0 text-xs text-app-muted"
							>{item.size.toLocaleString('en-US')} B</span
						>
					{/if}
				</li>
			{:else}<li class="py-8 text-center text-app-muted">This folder is empty.</li>{/each}
		</ul>
		<Pager label="File pages" next={data.files.next_cursor} />
	{/if}
</div>
