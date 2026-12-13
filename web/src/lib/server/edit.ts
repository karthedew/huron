import { createHash } from 'node:crypto';
import { error, fail, redirect, type RequestEvent } from '@sveltejs/kit';
import { capabilities, catalogCapabilities } from '$lib/capabilities';
import { ORGANIZATION_LIMIT } from '$lib/organizations';
import { api, guarded, fail as failRead, type GuardEvent } from './guard';
import { HuronApiError } from './huron-api';
import { formToken, submission } from './forms';

type Target = { org: string } | { catalog: string; identifier?: string };
const binding = ['id', 'tag', 'nameHash', 'descriptionHash'];
const limit = 65536;

function digest(value: string) {
	return createHash('sha256').update(value).digest('hex');
}

function text(value: unknown) {
	if (value === undefined) return '';
	if (typeof value !== 'string' || value.length > limit || value.includes('\0')) return null;
	return value.replace(/\r\n?/g, '\n');
}

async function snapshot(event: GuardEvent, target: Target) {
	const client = api(event);
	if ('org' in target) {
		const [{ value, tag }, account] = await Promise.all([
			client.organizationForEdit(target.org),
			client.whoami()
		]);
		if (
			value.declared ||
			!capabilities(account.roles, { organizationId: value.id }).administerOrganization
		)
			error(403);
		return {
			name: text(value.display_name),
			description: text(value.description),
			id: value.id,
			tag,
			draft: false
		};
	}
	const [catalog, account, orgs] = await Promise.all([
		client.catalogForEdit(target.catalog),
		client.whoami(),
		client.organizations({ limit: ORGANIZATION_LIMIT })
	]);
	const allowed = catalogCapabilities(account.roles, catalog.value, orgs.items);
	if (target.identifier !== undefined) {
		const { value, tag } = await client.collectionForEdit(target.catalog, target.identifier);
		if (!allowed.contribute) error(403);
		return {
			name: text(value.metadata.title),
			description: text(value.metadata.description),
			id: value.id,
			tag,
			draft: value.state === 'draft'
		};
	}
	if (!allowed.administerCatalog) error(403);
	const { value, tag } = catalog;
	return {
		name: text(value.display_name),
		description: text(value.description),
		id: value.id,
		tag,
		draft: false
	};
}

/** Use complete editable values, never a collection summary or a rendered metadata row. */
export async function editor(event: GuardEvent, target: Target) {
	const data = await guarded(event, snapshot(event, target));
	const nameHash = digest(data.name ?? '');
	const descriptionHash = digest(data.description ?? '');
	const csrf = formToken(event, 'edit', data.id, data.tag, nameHash, descriptionHash);
	return { ...data, nameHash, descriptionHash, csrf };
}

const messages = {
	conflict:
		'Someone saved changes while you were editing. Review the current values before saving again.',
	validation: 'Check the schema and the required fields. Your changes have not been saved.',
	unknown: 'Save status unknown. Compare the current values with your changes before trying again.',
	version: 'The revision could not be verified. Review the current values before saving again.',
	name: 'Enter a display name.',
	size: 'Use at most 65,536 characters in each field.'
};

/** Keep user input even when a second writer wins the race to the API. */
export async function saveDetails(event: RequestEvent, target: Target, returnTo: string) {
	const form = await submission(event, 'edit', ['name', 'description', 'review'], binding);
	if (form.name === undefined || form.description === undefined) error(400);
	const original = await guarded(event, snapshot(event, target));
	if (original.id !== form.id) error(409, { message: 'This record was replaced.' });
	if (original.name === null || original.description === null) error(422);
	const nameChanged = digest(form.name) !== form.nameHash;
	const descriptionChanged = digest(form.description) !== form.descriptionHash;
	const fields = {
		name: form.name,
		description: form.description,
		nameChanged,
		descriptionChanged,
		id: form.id,
		tag: form.tag
	};
	const issue = (status: number, key: keyof typeof messages, invalid: string[] = []) =>
		fail(status, {
			...fields,
			message: messages[key],
			invalid,
			review: ['conflict', 'unknown', 'version'].includes(key)
		});
	if (form.name.length > limit || form.description.length > limit) return issue(422, 'size');
	if (original.tag !== form.tag) return issue(412, 'conflict');
	const isDetails = 'org' in target || target.identifier === undefined;
	if (isDetails && !form.name.trim()) return issue(422, 'name', ['name']);
	const changes = {
		...(nameChanged ? (isDetails ? { display_name: form.name } : { title: form.name }) : {}),
		...(descriptionChanged ? { description: form.description } : {})
	};
	if (!Object.keys(changes).length) redirect(303, returnTo);
	const client = api(event);
	try {
		if ('org' in target) await client.updateOrganization(target.org, form.tag, changes);
		else if (isDetails) await client.updateCatalog(target.catalog, form.tag, changes);
		else await client.updateCollection(original.id, form.tag, { metadata: changes });
	} catch (failure) {
		if (!(failure instanceof HuronApiError)) throw failure;
		if (failure.status === 412) return issue(412, 'conflict');
		if (failure.status === 428) return issue(428, 'version');
		if (failure.status === 422) {
			const problems = failure.context.problems;
			const paths = Array.isArray(problems) ? problems.slice(0, 50).map((item) => item?.path) : [];
			return issue(422, 'validation', [
				...(paths.includes('/title') ? ['name'] : []),
				...(paths.includes('/description') ? ['description'] : [])
			]);
		}
		if (failure.status >= 500) return issue(503, 'unknown');
		failRead(event, failure);
	}
	redirect(303, returnTo + '?saved=1');
}
