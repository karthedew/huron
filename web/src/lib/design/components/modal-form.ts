import { enhance } from '$app/forms';
import type { SubmitFunction } from '@sveltejs/kit';

/** Keep standalone forms as native POSTs. Dialogs handle the result on the current page. */
export function modalForm(form: HTMLFormElement, submit?: SubmitFunction) {
	if (submit) return enhance(form, submit);
}
