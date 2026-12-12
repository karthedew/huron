import { error } from '@sveltejs/kit';
import { readSearch, hasErrors } from '$lib/search';
import { api, guarded } from '$lib/server/guard';
import { requestCookies } from '$lib/server/cookies';
import { ORGANIZATION_LIMIT, shellOrganization } from '$lib/organizations';
import { match as segment } from '../../../../params/segment';
import type { PageServerLoad } from './$types';

/** Discovery has no catalog cutoff. The visible organization selector remains bounded. */
export const load = (async (event) => {
	const params = event.url.searchParams;
	const { search, errors, pendingLabel } = readSearch(params, { drafts: false });
	const kind = params.get('type') ?? '';
	const requested = params.get('organization');
	const drafts = params.get('drafts') === '1';
	if (
		(requested && !segment(requested)) ||
		!['', 'catalog', 'namespace', 'collection', 'schema'].includes(kind)
	)
		error(400);
	const client = api(event);
	const page = await guarded(event, client.organizations({ limit: ORGANIZATION_LIMIT }));
	const choices = page.items.map(shellOrganization);
	const remembered = requestCookies(event).rememberedOrganization();
	const organization =
		requested || choices.find((o) => o.name === remembered)?.name || choices[0]?.name || null;
	if (organization && !choices.some((o) => o.name === organization))
		choices.push(shellOrganization(await guarded(event, client.organization(organization))));
	const labels = search.labels.map((f) => f.key + '=' + f.value);
	if (new Set(search.labels.map((f) => f.key)).size < labels.length)
		errors.label = 'Use each label key only once.';
	const results =
		!organization || hasErrors(errors)
			? null
			: await guarded(
					event,
					client.discover(organization, search.q, {
						kind,
						drafts,
						labels,
						cursor: search.cursor,
						limit: 25
					})
				);
	return { organization, choices, kind, drafts, search, results, errors, pendingLabel, labels };
}) satisfies PageServerLoad;
