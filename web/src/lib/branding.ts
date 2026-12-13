import { env } from '$env/dynamic/public';

const DEFAULT_NAME = 'Datalake';

/** Read the public name at runtime. A null result means the operator supplied an invalid name. */
export function configuredDatalakeName(): string | null {
	const raw = env.PUBLIC_DATALAKE_NAME ?? DEFAULT_NAME;
	const name = raw.trim();
	return name && !/[<>\p{Cc}]/u.test(raw) && Array.from(raw).length <= 80 ? name : null;
}

/** Keep the public docs and error pages readable even when the service cannot start. */
export function datalakeName(): string {
	return configuredDatalakeName() ?? DEFAULT_NAME;
}
