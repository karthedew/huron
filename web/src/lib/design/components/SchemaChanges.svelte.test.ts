import { render, screen, within } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import SchemaChanges from './SchemaChanges.svelte';

describe('resolved schema changes', () => {
	it('shows the exact values, absent rules, and a notice for an incomplete comparison', () => {
		render(SchemaChanges, {
			props: {
				comparison: {
					previous: 2,
					current: 3,
					truncated: true,
					items: [
						{ action: 'Added', path: '/required/start', before: '', after: 'true' },
						{
							action: 'Changed',
							path: '/properties/size',
							before: '0',
							after: '9223372036854775807'
						}
					]
				}
			}
		});
		const [added, changed] = screen.getAllByRole('article');
		expect(within(added).getByRole('heading')).toHaveTextContent('Added /required/start');
		expect(added).toHaveTextContent('Absent');
		expect(within(changed).getByText('9223372036854775807')).toBeVisible();
		expect(screen.getByText('Showing the first 200 changes.')).toBeVisible();
	});

	it.each([
		[null, 'There is no earlier version of this schema.'],
		[1, 'No resolved rules changed.']
	] as const)('explains an empty comparison with previous version %s', (previous, message) => {
		render(SchemaChanges, { props: { comparison: { previous, current: 2, items: [] } } });
		expect(screen.getByText(message)).toBeVisible();
	});
});
