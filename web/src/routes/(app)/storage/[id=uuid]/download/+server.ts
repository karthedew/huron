import { error } from '@sveltejs/kit';
import { api, guarded } from '$lib/server/guard';
import type { RequestHandler } from './$types';

/** Relay bytes from the verified reader. Supply our own attachment headers. */
export const GET: RequestHandler = async (event) => {
	const path = event.url.searchParams.get('path');
	if (!path || path.length > 1024) error(400);
	const name = path.split('/').at(-1) || 'download';
	const body = await guarded(
		event,
		api(event).download(event.params.id, path, event.request.signal)
	);
	return new Response(body, {
		headers: {
			'content-type': 'application/octet-stream',
			'content-disposition':
				"attachment; filename*=UTF-8''" +
				encodeURIComponent(name).replace(/['()*]/g, (c) => '%' + c.charCodeAt(0).toString(16)),
			'cache-control': 'private, no-store',
			'x-content-type-options': 'nosniff',
			'content-security-policy': "default-src 'none'; sandbox"
		}
	});
};
