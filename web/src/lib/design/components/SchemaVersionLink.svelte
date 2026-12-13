<script lang="ts">
	import { resolve } from '$app/paths';
	import type { SchemaRef } from '$api/types';

	/** Include the source only when the version is known to belong to that organization. */
	let { schema, organization }: { schema: SchemaRef; organization?: string } = $props();
	const href = $derived(
		resolve('/(app)/schemas/[id=uuid]', { id: schema.id }) +
			(organization ? '?organization=' + encodeURIComponent(organization) : '')
	);
</script>

<a class="wrap-anywhere underline underline-offset-2" {href}>{schema.name} v{schema.version}</a>
