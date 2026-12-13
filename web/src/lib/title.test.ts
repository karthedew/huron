import { describe, expect, it } from 'vitest';
import { pageTitle } from './title';

describe('pageTitle', () => {
	it('names the page, its context and Datalake', () => {
		expect(pageTitle('Catalogs', 'Heliophysics Division')).toBe(
			'Catalogs · Heliophysics Division · Datalake'
		);
	});

	it('is just Datalake without parts, and skips empty ones', () => {
		expect(pageTitle()).toBe('Datalake');
		expect(pageTitle('Account', '')).toBe('Account · Datalake');
	});
});
