<script lang="ts">
	import { resolve } from '$app/paths';
	import { Plus, Pencil, CircleCheck, UserRoundCog } from '@lucide/svelte';
	import { tasks, type Task, type Location } from '$lib/management';
	let { task, label, ...location }: { task: Task; label?: string } & Location = $props();
	const query = $derived(new URLSearchParams(location).toString());
	const url = $derived(
		resolve('/(app)/manage/[task=segment]', { task }) + (query ? '?' + query : '')
	);
	const Icon = $derived(
		task === 'access'
			? UserRoundCog
			: task === 'activate'
				? CircleCheck
				: ['organization', 'catalog', 'namespace', 'collection', 'schema'].includes(task)
					? Plus
					: Pencil
	);
</script>

<a class="action" href={url}><Icon size={14} />{label ?? tasks[task][0]}</a>
