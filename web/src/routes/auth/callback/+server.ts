import { redirect } from '@sveltejs/kit';
import { authDependencies, finishSignIn } from '$lib/server/oidc';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ cookies, locals, url, request }) => {
	const location = await finishSignIn(
		{ cookies, url, signedIn: locals.user !== null },
		authDependencies(request.headers.get('traceparent'))
	);
	redirect(303, location);
};
