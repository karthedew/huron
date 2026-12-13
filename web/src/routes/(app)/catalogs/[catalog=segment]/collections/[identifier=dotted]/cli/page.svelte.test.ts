import { render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it } from 'vitest';
import type { Collection, RoleGrant } from '$api/types';
import { catalogPageData, catalogRole, collectionOf } from '$lib/testing/catalog-data';
import Page from './+page.svelte';
const INCOMPATIBLE = {
	state: 'incomplete',
	schema_override: { type: 'object' },
	problems: [{ path: '/', message: 'schema override is incompatible', rule: 'schema_incompatible' }]
} satisfies Partial<Collection>;
async function show({
	collection = {},
	roles = [],
	problems = [],
	schemaResolved = true
}: {
	collection?: Partial<Collection>;
	roles?: RoleGrant[];
	problems?: { field: string | null; message: string }[];
	schemaResolved?: boolean;
} = {}) {
	void schemaResolved;
	render(Page, {
		props: {
			data: {
				...catalogPageData({ roles }),
				collection: collectionOf(collection),
				trail: [],
				hasProblems: problems.length > 0
			},
			params: { catalog: 'heliophysics', identifier: 'solar-wind.ace.mag-l2-2024' },
			form: undefined
		}
	});
	await tick();
}
function hints() {
	return within(screen.getByRole('region', { name: 'With the CLI' })).getAllByRole('region');
}
function command(title: string): string {
	const field = within(screen.getByRole('region', { name: title })).getByRole('textbox');
	return field instanceof HTMLTextAreaElement ? field.value : '';
}
describe('collection CLI', () => {
	it('shows contributors how to replace or remove a schema override that no longer fits', async () => {
		await show({
			collection: INCOMPATIBLE,
			roles: [catalogRole('contributor')],
			problems: [{ field: null, message: INCOMPATIBLE.problems[0].message }],
			schemaResolved: false
		});
		expect(hints().map((hint) => hint.querySelector('p')?.textContent)).toEqual([
			'Select this collection',
			'Replace the schema override with one that fits the catalog schema',
			'Remove the schema override',
			'Assign a registry schema'
		]);
		expect(command('Replace the schema override with one that fits the catalog schema')).toBe(
			'datalake --catalog heliophysics set override <override.json> heliophysics.solar-wind.ace.mag-l2-2024'
		);
		expect(command('Remove the schema override')).toBe(
			'datalake --catalog heliophysics unset override heliophysics.solar-wind.ace.mag-l2-2024'
		);
		expect(
			screen.queryByRole('region', { name: 'Complete the metadata, then publish it' })
		).toBeNull();
	});

	it('shows readers how to check the collection out, and only that', async () => {
		await show({ roles: [catalogRole('reader')] });
		expect(hints()).toHaveLength(1);
		expect(command('Select this collection')).toBe(
			'datalake --catalog heliophysics checkout heliophysics.solar-wind.ace.mag-l2-2024'
		);
	});

	it('shows contributors how to pin a registered schema', async () => {
		await show({ roles: [catalogRole('contributor')] });
		expect(command('Assign a registry schema')).toBe(
			'datalake --catalog heliophysics set schema <schema-id> heliophysics.solar-wind.ace.mag-l2-2024'
		);
		expect(screen.queryByRole('region', { name: 'Activate this draft' })).toBeNull();
	});

	it('offers to clear a conflicting pin when there is no inline override', async () => {
		await show({
			collection: {
				...INCOMPATIBLE,
				schema_id: '0192f2a4-0000-7000-8000-000000000207',
				schema_override: null
			},
			roles: [catalogRole('contributor')]
		});
		expect(command('Clear the collection schema pin')).toBe(
			'datalake --catalog heliophysics unset schema heliophysics.solar-wind.ace.mag-l2-2024'
		);
		expect(screen.queryByRole('region', { name: 'Remove the schema override' })).toBeNull();
		expect(
			screen.queryByRole('region', { name: 'Complete the metadata, then publish it' })
		).toBeNull();
	});

	it('shows contributors how to activate a draft and complete its metadata', async () => {
		await show({
			collection: { state: 'draft' },
			roles: [catalogRole('contributor')],
			problems: [{ field: null, message: "'description' is a required property" }]
		});
		expect(hints().map((hint) => hint.querySelector('p')?.textContent)).toEqual([
			'Select this collection',
			'Complete the metadata, then publish it',
			'Activate this draft',
			'Assign a registry schema'
		]);
		expect(command('Activate this draft')).toBe(
			'datalake --catalog heliophysics activate collection heliophysics.solar-wind.ace.mag-l2-2024'
		);
	});

	it('shows contributors how to complete the metadata of an incomplete collection', async () => {
		await show({
			collection: { state: 'incomplete' },
			roles: [catalogRole('catalog_admin')],
			problems: [{ field: null, message: "'mission' is a required property" }]
		});
		expect(command('Complete the metadata, then publish it')).toBe(
			'datalake --catalog heliophysics edit meta heliophysics.solar-wind.ace.mag-l2-2024\n' +
				'datalake --catalog heliophysics publish meta heliophysics.solar-wind.ace.mag-l2-2024'
		);
	});
});
