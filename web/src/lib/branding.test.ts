import { afterEach, describe, expect, it, vi } from 'vitest';
import { configuredDatalakeName, datalakeName } from './branding';
import { pageTitle } from './title';

const environment = vi.hoisted((): Record<string, string> => ({}));
vi.mock('$env/dynamic/public', () => ({ env: environment }));

afterEach(() => {
	delete environment.PUBLIC_DATALAKE_NAME;
});

describe('datalake name', () => {
	it('uses Datalake when the operator omits the setting', () => {
		expect(datalakeName()).toBe('Datalake');
	});

	it('trims a configured name and uses it on every page', () => {
		environment.PUBLIC_DATALAKE_NAME = '  Oceans & Ice  ';
		expect(datalakeName()).toBe('Oceans & Ice');
		expect(pageTitle('Search', 'Climate')).toBe('Search · Climate · Oceans & Ice');
	});

	it('measures the limit in code points', () => {
		const name = '🛰'.repeat(80);
		environment.PUBLIC_DATALAKE_NAME = name;
		expect(configuredDatalakeName()).toBe(name);
	});

	it.each(['', '   ', 'A\nB', '<tag', 'tag>', '\tName', 'A\u009fB', '🛰'.repeat(81)])(
		'rejects %j but has a fallback for public documentation',
		(name) => {
			environment.PUBLIC_DATALAKE_NAME = name;
			expect(configuredDatalakeName()).toBeNull();
			expect(datalakeName()).toBe('Datalake');
		}
	);
});
