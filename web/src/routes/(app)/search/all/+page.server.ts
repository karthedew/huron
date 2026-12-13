import { redirect } from '@sveltejs/kit';
import { resolve } from '$app/paths';
import type { PageServerLoad } from './$types';

/** Keep bookmarks from the former ranked search page. */
export const load = (({ url }) => {
	const params = new URLSearchParams(url.searchParams);
	if (!params.get('type')) params.set('type', 'all');
	redirect(303, resolve('/(app)/search') + '?' + params);
}) satisfies PageServerLoad;
