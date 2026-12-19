import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import { schemaView } from '$lib/schema-view';
import { catalogPageData } from '$lib/testing/catalog-data';
import type { SchemaDraft, PublicationReview } from '$lib/management';
import ManagementForm, { type ManagementData } from '$design/components/ManagementForm.svelte';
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

function pageData(overrides: Partial<ManagementData>) {
	const data: ManagementData = {
		polaris: false,
		files: false,
		organization: 'helio',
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
		latest: null,
		options: [{ id: latest.parent, label: 'weather v1 · organization' }],
		more: false,
		query: 'org=helio&series=wind',
		...overrides
	};
	return { ...catalogPageData(), ...data };
}

function show(source: SchemaDraft | null, proposal?: PublicationReview) {
	render(Page, {
		props: {
			data: pageData({ latest: source }),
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

describe('management forms', () => {
	it.each([
		[true, false],
		[false, true],
		[true, true]
	])('offers only enabled backends for creation with Polaris %s and files %s', (polaris, files) => {
		const data = pageData({ task: 'catalog', org: 'helio', polaris, files });
		render(Page, { props: { data, params: { task: 'catalog' }, form: null } });
		expect(screen.getByRole('combobox', { name: 'Backend' })).toHaveValue('inherit');
		expect(!!screen.queryByRole('option', { name: 'Polaris' })).toBe(polaris);
		expect(!!screen.queryByRole('option', { name: /filesystem/ })).toBe(files);
	});
	it.each([
		{ task: 'catalog', org: 'helio', catalog: '', path: '', back: '/orgs/helio' },
		{ task: 'organization', org: '', catalog: '', path: '', back: '/orgs' },
		{ task: 'access', org: '', catalog: '', path: '', back: '/admin' },
		{
			task: 'policy',
			org: 'helio',
			catalog: 'heliophysics',
			path: 'solar.wind',
			back: '/catalogs/heliophysics/namespaces/solar.wind'
		}
	] as const)('returns to $back on cancel for $task', ({ task, org, catalog, path, back }) => {
		const data = pageData({ task, org, catalog, path, query: '' });
		render(Page, { props: { data, params: { task }, form: null } });
		expect(screen.getByRole('link', { name: 'Cancel' })).toHaveAttribute('href', back);
	});

	it.each(['namespace', 'policy'] as const)(
		'only locks the existing namespace policy for %s',
		(task) => {
			const data = pageData({
				task,
				catalog: 'heliophysics',
				path: 'solar.wind',
				collections: 1,
				allowed: true
			});
			render(Page, { props: { data, params: { task }, form: null } });
			const allowed = screen.getByRole('checkbox', { name: /Allow collections/ });
			if (task === 'namespace') {
				expect(allowed).toBeEnabled();
				expect(allowed).not.toBeChecked();
			} else {
				expect(allowed).toBeDisabled();
				expect(allowed).toBeChecked();
				expect(
					screen.getByText('This namespace contains 0 child namespaces and 1 collection.')
				).toBeVisible();
			}
		}
	);

	it('posts the dialog to the scoped action and cancels without navigation', async () => {
		const data = pageData({ task: 'catalog', query: 'org=helio' });
		let closed = false;
		const props = {
			data,
			form: null,
			back: '/orgs/helio',
			oncancel: () => {
				closed = true;
			}
		};
		const { rerender } = render(ManagementForm, { props });
		const submit = screen.getByRole('button', { name: 'Create catalog' });
		expect(submit.closest('form')).toHaveAttribute('action', '/manage/catalog?/save&org=helio');
		const cancel = screen.getByRole('button', { name: 'Cancel' });
		expect(cancel).toHaveAttribute('type', 'button');
		await fireEvent.click(cancel);
		expect(closed).toBe(true);
		await rerender({ ...props, saving: true });
		expect(submit).toBeDisabled();
		expect(cancel).toBeDisabled();
	});
});

describe('schema publication form', () => {
	it('explains required fields and offers a separate validation step', async () => {
		show(null);
		const validate = screen.getByRole('button', { name: 'Validate schema' });
		expect(validate).toHaveAttribute('name', 'validate');
		expect(validate).toHaveValue('yes');
		await fireEvent.click(screen.getByText('JSON Schema 2020-12 rules and example'));
		expect(screen.getByText(/"required": \["approved"\]/)).toBeVisible();
		expect(screen.getByRole('link', { name: /All supported rules/ })).toHaveAttribute(
			'href',
			'/docs/concepts/metadata-and-schemas/#the-allowed-subset-of-json-schema'
		);
	});

	it('clears a previous validation result as soon as the author edits the document', async () => {
		render(ManagementForm, {
			props: {
				data: pageData({}),
				back: '/schemas',
				form: {
					validated: true,
					message: '',
					values: { document: '{"type":"object"}' },
					review: null,
					preview: null,
					confirmation: ''
				}
			}
		});
		expect(screen.getByRole('status')).toHaveTextContent('Schema is valid.');
		await fireEvent.input(screen.getByRole('textbox', { name: 'Schema document (JSON)' }), {
			target: { value: '{}' }
		});
		expect(screen.queryByRole('status')).toBeNull();
	});

	it('starts a new series without a parent and offers an exact version as an alternative', () => {
		show(null);
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('New schema');
		expect(screen.getByRole('textbox', { name: 'Schema name' })).toHaveValue('');
		expect(screen.getByRole('radio', { name: 'Start from scratch' })).toBeChecked();
		expect(screen.getByRole('radio', { name: 'Extend an existing version' })).not.toBeChecked();
		const submit = screen.getByRole('button', { name: 'Review version' });
		expect(submit).toBeVisible();
		expect(submit.closest('form')).toHaveAttribute('action', '?/save&org=helio&series=wind');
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
