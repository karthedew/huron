import { createHmac, timingSafeEqual } from 'node:crypto';
import { error, type RequestEvent } from '@sveltejs/kit';
import { getConfig, publicOrigin } from './config';
import { requestCookies } from './cookies';
import { requireUser, type GuardEvent } from './guard';

/** Bind the signed form to a live session, the route and the exact operation. */
export function formToken(event: GuardEvent, action: string, ...context: string[]): string {
	requireUser(event);
	const id = requestCookies(event).session();
	if (!id) error(403);
	return createHmac('sha256', id)
		.update(JSON.stringify([event.url.pathname, action, ...context]))
		.digest('hex');
}

/** Reject unexpected form fields before an action builds any API request. */
export async function submission(
	event: RequestEvent,
	action: string,
	fields: string[],
	context: string[] = []
) {
	if (event.request.headers.get('origin') !== publicOrigin(getConfig(), event.url)) error(403);
	const body = await event.request.formData();
	const allowed = new Set(['csrf', ...fields, ...context]);
	const values: Record<string, string> = Object.create(null);
	for (const [key, value] of body) {
		if (
			!allowed.has(key) ||
			Object.hasOwn(values, key) ||
			typeof value !== 'string' ||
			value.includes('\0')
		)
			error(400);
		values[key] = value.replace(/\r\n?/g, '\n');
	}
	if (context.some((key) => !values[key])) error(400);
	const actual = Buffer.from(values.csrf ?? '');
	const expected = Buffer.from(formToken(event, action, ...context.map((k) => values[k])));
	if (actual.length !== expected.length || !timingSafeEqual(actual, expected)) error(403);
	return values;
}
