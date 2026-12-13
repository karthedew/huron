import { render, screen, within } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import { schemaView } from '$lib/schema-view';
import { catalogPageData } from '$lib/testing/catalog-data';
import type { SchemaDraft, PublicationReview } from '$lib/management';
import Page from './+page.svelte';

const latest = {
	id: '0192f2a4-0000-7000-8000-000000000210',
	parent: '0192f2a4-0000-7000-8000-000000000209',
	name: 'wind',
	version: 2,
	document: '{"type":"object","properties":{"speed":{"type":"number"}}}'
};
const review: PublicationReview = {
	latest_id: latest.id,
	catalogs: 2,
	children: 4,
	pins: 5,
	comparison: {
		current: 3,
		previous: 2,
		items: [{ path: '/required/speed', action: 'Added', before: '', after: 'true' }]
	},
	resolved: schemaView({ properties: { inherited: { type: 'string' }, speed: { type: 'number' } } })
};

function show(source: SchemaDraft | null, proposal?: PublicationReview) {
	render(Page, {
		props: {
			data: {
				...catalogPageData(),
				task: 'schema',
				org: 'helio',
				catalog: '',
				path: '',
				identifier: '',
				id: 'org',
				tag: 'revision',
				roles: [],
				sources: [],
				csrf: 'token',
				collections: 0,
				children: 0,
				allowed: false,
				override: '',
				currentSchema: '',
				problems: 0,
				latest: source,
				options: [{ id: latest.parent, label: 'weather v1 · organization' }],
				more: false,
				query: 'org=helio&series=wind'
			},
			params: { task: 'schema' },
			form: proposal
				? {
						values: {
							name: latest.name,
							document: latest.document,
							inheritance: 'extend',
							parent: latest.parent
						},
						review: proposal,
						preview: null,
						confirmation: 'reviewed',
						message: ''
					}
				: null
		}
	});
}

describe('schema publication form', () => {
	it('starts a new series without a parent and offers an exact version as an alternative', () => {
		show(null);
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('New schema');
		expect(screen.getByRole('textbox', { name: 'Schema name' })).toHaveValue('');
		expect(screen.getByRole('radio', { name: 'Start from scratch' })).toBeChecked();
		expect(screen.getByRole('radio', { name: 'Extend an existing version' })).not.toBeChecked();
		expect(screen.getByRole('button', { name: 'Review version' })).toBeVisible();
		expect(screen.queryByRole('button', { name: 'Publish version' })).toBeNull();
	});

	it('fixes the series and retains the authored rules and parent on a new version', () => {
		show(latest);
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('New version');
		expect(screen.getByText('wind v3')).toBeVisible();
		expect(screen.queryByRole('textbox', { name: 'Schema name' })).toBeNull();
		expect(screen.getByRole('radio', { name: 'Extend an existing version' })).toBeChecked();
		expect(screen.getByRole('combobox', { name: 'Parent schema' })).toHaveValue(latest.parent);
		expect(screen.getByRole('textbox', { name: 'Schema document (JSON)' })).toHaveValue(
			latest.document
		);
	});

	it('shows impact and resolved rules before confirmation', () => {
		show(latest, review);
		const impact = screen.getByRole('region', { name: 'wind v3' });
		expect(within(impact).getByRole('link', { name: 'v2' })).toHaveAttribute(
			'href',
			'/schemas/' + latest.id + '?view=uses&organization=helio'
		);
		expect(
			within(impact)
				.getAllByRole('definition')
				.map((node) => node.textContent)
		).toEqual(['2', '5', '4']);
		expect(screen.getByRole('heading', { name: 'Changes from v2 to v3' })).toBeVisible();
		expect(screen.getByRole('article')).toHaveTextContent('Added /required/speed');
		expect(screen.getByRole('table', { name: 'Preview fields' })).toHaveTextContent('inherited');
		expect(screen.getByRole('button', { name: 'Edit schema' })).toBeVisible();
		expect(screen.getByRole('button', { name: 'Publish version' })).toBeVisible();
	});

	it('requires another review when the latest version changes while reviewing', () => {
		show({ ...latest, id: 'new-version', version: 3, document: '{}' }, review);
		expect(screen.getByRole('alert')).toHaveTextContent('latest version changed');
		expect(screen.queryByRole('button', { name: 'Publish version' })).toBeNull();
		expect(screen.getByRole('textbox', { name: 'Schema document (JSON)' })).toHaveValue(
			latest.document
		);
		expect(screen.getByText('Current rules in v3')).toBeVisible();
	});

	it('keeps the default root parentless', () => {
		const root = { ...latest, name: 'huron-base', parent: '' };
		show(root);
		expect(screen.queryByRole('radio')).toBeNull();
		expect(screen.getByText(/huron-base has no parent/)).toBeVisible();
	});

	it('leaves a long source document intact and sends the user to the CLI', () => {
		show({ ...latest, document: null });
		expect(screen.getByRole('alert')).toHaveTextContent('65,536');
		expect(screen.queryByRole('textbox')).toBeNull();
		expect(screen.queryByRole('button')).toBeNull();
	});
});
