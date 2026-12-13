<script lang="ts">
	import OrganizationList from '$design/components/OrganizationList.svelte';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();
</script>

<OrganizationList
	{data}
	title="All organizations"
	description="Every organization you can see."
	pagination={{ next: data.nextCursor }}
/>
