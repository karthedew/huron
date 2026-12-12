<script lang="ts">
	import { resolve } from '$app/paths';
	import DetailsEditor from '$design/components/DetailsEditor.svelte';
	import { pageTitle } from '$lib/title';
	import type { PageProps } from './$types';
	let { data, form, params }: PageProps = $props();
	const back = $derived(resolve('/(app)/orgs/[org=segment]', { org: params.org }));
</script>

<svelte:head
	><title>{pageTitle('Edit organization', data.organizationDetails.display_name)}</title
	></svelte:head
>
<DetailsEditor
	record={data.record}
	attempt={form}
	{back}
	action="saveOrganization"
	identifier={data.organizationDetails.name}
/>
