import { datalakeName } from './branding';

/** Name the page, its context from narrow to wide, and the configured datalake. */
export function pageTitle(...parts: readonly string[]): string {
	return [...parts.filter((part) => part !== ''), datalakeName()].join(' · ');
}
