<script lang="ts">
	import { resolve } from '$app/paths';
	import { ArrowLeft } from '@lucide/svelte';
	import ManagementForm from '$design/components/ManagementForm.svelte';
	import { tasks } from '$lib/management';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form }: PageProps = $props();
	const task = $derived(data.task);
	const info = $derived(tasks[task]);
	const title = $derived(data.latest ? 'New version' : info[0]);
	const reviewing = $derived(form?.review && form.review.latest_id === (data.latest?.id ?? null));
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
			return resolve('/(app)/admin');
		}
		if (catalog) return resolve('/(app)/catalogs/[catalog=segment]/(overview)', { catalog });
		if (org) return resolve('/(app)/orgs/[org=segment]', { org });
		return resolve('/(app)/orgs');
	});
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
		{#if reviewing}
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
	<ManagementForm {data} {form} {back} />
</div>
