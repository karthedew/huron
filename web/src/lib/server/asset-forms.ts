import { error, fail, redirect, type RequestEvent } from '@sveltejs/kit';
import { formToken, submission } from './forms';
import { fail as failRead, type GuardEvent } from './guard';
import { HuronApiError } from './huron-api';
import { match as uuid } from '../../params/uuid';

const inputs = {
	link: ['deployment', 'realm', 'nativeCatalog', 'component', 'identity'],
	unlink: ['confirm'],
	provision: ['kind', 'name'],
	retry: [],
	cancel: [],
	describe: ['kind', 'reference', 'mapping', 'level', 'metadata'],
	capture: ['mapping', 'level'],
	relate: ['target', 'relation', 'evidence'],
	publish: ['document']
};
export type Edit = keyof typeof inputs;
export type SignedForm = ReturnType<typeof signed>;
export type Draft = {
	action: Edit;
	message: string;
	values: Record<string, string>;
	review: boolean;
	tag: string;
};
export class Invalid extends Error {}

/** Sign the resource, its original ETag or version and any request selected on that resource. */
export function signed(event: GuardEvent, action: Edit, id: string, tag: string, subject = '-') {
	return { action, id, tag, subject, csrf: formToken(event, action, id, tag, subject) };
}

/** Recheck scope in the operation. Preserve only editable fields on a recoverable failure. */
export async function saveAsset(
	event: RequestEvent,
	action: Edit,
	write: (fields: Record<string, string>) => Promise<string>
) {
	const data = await submission(
		event,
		action,
		[...inputs[action], 'review'],
		['id', 'tag', 'subject']
	);
	const values: Record<string, string> = {};
	for (const key of inputs[action]) {
		const value = data[key] ?? '';
		if (value.length > 65536) error(413);
		values[key] = value;
	}
	const issue = (status: number, message: string, review = false) =>
		fail(status, { action, message, values, review, tag: data.tag } satisfies Draft);
	try {
		const location = await write(data);
		redirect(303, location);
	} catch (failure) {
		if (failure instanceof Invalid) return issue(422, failure.message);
		if (!(failure instanceof HuronApiError)) throw failure;
		if ([412, 428].includes(failure.status))
			return issue(
				failure.status,
				'The revision changed. Review the current record and your changes before you save again.',
				true
			);
		if (failure.status === 409)
			return issue(
				409,
				'This action conflicts with the current state. Check the link, child records and open requests.',
				true
			);
		if (failure.status === 422 || failure.status === 400)
			return issue(
				422,
				'Check the names, profile and required fields. Your changes were not saved.'
			);
		if (failure.status >= 500)
			return issue(
				503,
				'Save status unknown. Check the current record before you try again.',
				true
			);
		failRead(event, failure);
	}
}

export function reviewed(form: Record<string, string>, id: string, tag: string) {
	if (form.id !== id) error(409);
	if (form.tag !== tag)
		throw new HuronApiError({ status: 412, code: 'VERSION_CONFLICT', title: 'Version changed' });
}

export function validID(value: string) {
	if (!value || !uuid(value)) throw new Invalid('Enter a valid UUID.');
	return value;
}
