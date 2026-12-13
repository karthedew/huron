<script lang="ts">
	import OrganizationList from '$design/components/OrganizationList.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

<OrganizationList
	{data}
	title="Organizations"
	description={data.organizationList.length ? 'Choose the organization to open.' : undefined}
/>
