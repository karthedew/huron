import { editor, saveDetails } from '$lib/server/edit';
import type { Actions, PageServerLoad } from './$types';

export const load = (async (event) => ({
	record: await editor(event, event.params)
})) satisfies PageServerLoad;
export const actions = {
	saveOrganization: (event) =>
		saveDetails(
			event,
			event.params,
			event.url.pathname.slice(0, event.url.pathname.lastIndexOf('/'))
		)
} satisfies Actions;
