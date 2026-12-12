import { describe, expect, it } from 'vitest';
import { listBadge, statePresentation } from './collection-state';

describe('statePresentation', () => {
	it('presents the three states of a collection', () => {
		expect(statePresentation('active')).toEqual({ label: 'Active', tone: 'ok', explanation: null });
		expect(statePresentation('incomplete')).toEqual({
			label: 'Incomplete',
			tone: 'warn',
			explanation: "The catalog's schema now requires fields this collection lacks."
		});
		expect(statePresentation('draft')).toMatchObject({ label: 'Draft', tone: 'neutral' });
		expect(statePresentation('draft').explanation).toBe(
			'Only contributors and administrators can see this draft until activation.'
		);
	});

	it('explains an incomplete collection whose schema override no longer fits', () => {
		expect(statePresentation('incomplete', { schemaIncompatible: true })).toEqual({
			label: 'Incomplete',
			tone: 'warn',
			explanation: 'The collection and catalog schemas have conflicting requirements.'
		});
		expect(statePresentation('draft', { schemaIncompatible: true }).label).toBe('Draft');
		expect(statePresentation('incomplete', { schemaIncompatible: false }).explanation).toBe(
			"The catalog's schema now requires fields this collection lacks."
		);
	});

	it('shows an unknown state by its name', () => {
		expect(statePresentation('archived')).toEqual({
			label: 'archived',
			tone: 'neutral',
			explanation: null
		});
		expect(statePresentation('constructor').label).toBe('constructor');
	});
});

describe('listBadge', () => {
	it('marks every collection that is not active', () => {
		expect(listBadge('active')).toBeNull();
		expect(listBadge('draft')?.label).toBe('Draft');
		expect(listBadge('incomplete')?.tone).toBe('warn');
	});
});
