import { error, json } from '@sveltejs/kit';
import { api, guarded } from '$lib/server/guard';
import { MAX_TEXT_LENGTH } from '$lib/search';
import { match as segment } from '../../../../../params/segment';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async (event) => {
	const query = event.url.searchParams;
	const org = query.get('organization') ?? '';
	const q = (query.get('q') ?? '').trim();
	if (!segment(org) || !q || Array.from(q).length > MAX_TEXT_LENGTH) error(400);
	const result = await guarded(event, api(event).suggestions(org, q, event.request.signal));
	return json(result.items.slice(0, 5), { headers: { 'cache-control': 'private, no-store' } });
};
