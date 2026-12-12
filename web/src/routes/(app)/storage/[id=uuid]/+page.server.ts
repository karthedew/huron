import { error, redirect, fail, type RequestEvent } from '@sveltejs/kit';
import { base } from '$app/paths';
import { capabilities } from '$lib/capabilities';
import { api, guarded, fail as apiFailure } from '$lib/server/guard';
import { HuronApiError } from '$lib/server/huron-api';
import { formToken, submission } from '$lib/server/forms';
import { cursorParam } from '$lib/paging';
import { match as segment } from '../../../../params/segment';
import type { PageServerLoad, Actions } from './$types';

export const load = (async (event) => {
	const id = event.params.id;
	const client = api(event);
	const selected = event.url.searchParams.get('org');
	const path = event.url.searchParams.get('path') ?? '';
	if ((selected !== null && !segment(selected)) || path.length > 1024) error(400);
	const account = await guarded(event, client.whoami());
	const org = selected ? await guarded(event, client.organization(selected)) : null;
	if (org && (org.id !== id || !capabilities(account.roles).platformAdmin)) error(404);
	let operation = null;
	try {
		operation = await client.storage(id);
	} catch (e) {
		if (!org || !(e instanceof HuronApiError) || e.status !== 404) apiFailure(event, e);
	}
	const organization = org?.name ?? operation?.path.split('/')[0] ?? null;
	const rights = capabilities(account.roles, {
		catalogId: operation?.catalog_id ?? undefined,
		organizationId: operation?.organization_id
	});
	const files =
		operation?.kind === 'collection' && operation.state === 'ready'
			? await guarded(event, client.files(id, path, cursorParam(event.url)))
			: null;
	return {
		id,
		organization,
		org,
		operation,
		path,
		files,
		profiles: org ? (account.raw_profiles ?? []) : [],
		writer: rights.contribute,
		canRetry: operation?.kind === 'organization' ? rights.platformAdmin : rights.administerCatalog,
		csrf: formToken(event, operation ? 'retry' : 'bind', id, selected ?? '-')
	};
}) satisfies PageServerLoad;

async function apply(event: RequestEvent, retry: boolean) {
	const id = event.params.id!;
	const org = event.url.searchParams.get('org') ?? '';
	const form = await submission(event, retry ? 'retry' : 'bind', retry ? [] : ['profile'], [
		'id',
		'org'
	]);
	if (form.id !== id || form.org !== (org || '-')) error(400);
	const client = api(event);
	try {
		if (retry) await client.retryStorage(id);
		else {
			if (!segment(org) || !segment(form.profile ?? '')) error(400);
			await client.bindStorage(org, id, form.profile);
		}
	} catch (e) {
		if (!(e instanceof HuronApiError)) throw e;
		if (e.status === 409 || e.status === 422)
			return fail(e.status, {
				message: 'Check the profile, organization and current storage status.'
			});
		if (e.status >= 500)
			return fail(503, { message: 'Save status unknown. Refresh before trying again.' });
		apiFailure(event, e);
	}
	redirect(303, base + '/storage/' + id + (org ? '?org=' + org : ''));
}
export const actions = {
	bind: (event) => apply(event, false),
	retry: (event) => apply(event, true)
} satisfies Actions;
