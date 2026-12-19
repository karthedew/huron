import { render, screen, within } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import type { Discovery, RoleGrant } from '$api/types';
import { schemaView } from '$lib/schema-view';
import { schemaSummary } from '$lib/schemas';
import { schemaFixture, organizationFixture } from '$lib/testing/api-fixtures';
import { catalogPageData, catalogRole } from '$lib/testing/catalog-data';
import Page from './+page.svelte';

vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));

const NEWEST = '0192f2a4-0000-7000-8000-000000000210';
const orgAdmin = { scope: 'organization', scope_id: organizationFixture().id, role: 'org_admin' };
const platformAdmin = { scope: 'platform', scope_id: null, role: 'platform_admin' };

function show({
	platform = false,
	unnamedOwner = false,
	minimal = false,
	historical = false,
	roles = [] as RoleGrant[],
	uses = null as Discovery | null
} = {}) {
	const current = schemaSummary(
		schemaFixture({
			name: 'space-weather',
			version: 2,
			organization_id: platform ? null : organizationFixture().id
		})
	);
	const authored = schemaView({ properties: { mission: { type: 'string' } } });
	const resolved = schemaView({
		properties: { title: { type: 'string' }, mission: { type: 'string' } }
	});
	render(Page, {
		props: {
			data: {
				...catalogPageData({ roles }),
				view: uses ? 'uses' : 'fields',
				explorerEntries: [],
				explorerCursor: null,
				scope: uses ? 'helio' : null,
				choices: [organizationFixture()],
				changes: null,
				previous: null,
				versions: [],
				historyCursor: null,
				uses,
				schemaOrganization: platform || unnamedOwner ? null : organizationFixture(),
				entry: current,
				latestVersion: historical ? { ...current, version: 3, id: NEWEST } : current,
				parentSchema: platform || minimal ? null : schemaSummary(schemaFixture()),
				authoredSchema: minimal ? schemaView({ type: 'object' }) : authored,
				resolvedSchema: minimal ? schemaView({ type: 'object' }) : resolved
			},
			params: { id: schemaFixture().id },
			form: undefined
		}
	});
}

describe('a schema version', () => {
	it('shows the source, exact parent version and resolved fields separately from the authored document', () => {
		show();
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('space-weather v2');
		expect(screen.getAllByText('Heliophysics Division')[0]).toBeInTheDocument();
		expect(screen.getByRole('link', { name: 'huron-base v1' })).toHaveAttribute(
			'href',
			`/schemas/${schemaFixture().id}`
		);
		const resolved = screen.getByRole('table', { name: 'Resolved schema fields' });
		expect(within(resolved).getAllByRole('rowheader')).toHaveLength(2);
		const authored = screen.getByText('Authored schema');
		expect(authored.tagName).toBe('SUMMARY');
		expect(authored.closest('details')).not.toHaveAttribute('open');
		expect(screen.getByRole('link', { name: 'Back to schemas' })).toHaveAttribute(
			'href',
			'/schemas?organization=helio'
		);
		expect(document.title).toBe('space-weather v2 · Schemas · Datalake');
	});

	it('identifies a platform base version and returns to platform versions', () => {
		show({ platform: true });
		expect(screen.getByText('Shared bases', { selector: 'dd' })).toBeInTheDocument();
		expect(screen.getByText('Base schema')).toBeInTheDocument();
		expect(screen.getByRole('link', { name: 'Back to schemas' })).toHaveAttribute(
			'href',
			'/schemas?organization='
		);
	});

	it('does not call an organization schema a platform schema when its owner is beyond the source list', () => {
		show({ unnamedOwner: true, roles: [platformAdmin] });
		expect(screen.queryByRole('link', { name: 'New version' })).toBeNull();
		expect(screen.getByText('Organization')).toBeInTheDocument();
		expect(screen.queryByText('Shared bases', { selector: 'dd' })).toBeNull();
		expect(screen.getByRole('link', { name: 'Choose organization' })).toHaveAttribute(
			'href',
			'/orgs'
		);
	});

	it('keeps a minimal organization base independent from previous versions', () => {
		show({ minimal: true, roles: [orgAdmin] });
		expect(screen.getByText('Base schema')).toBeVisible();
		expect(screen.getByText('Latest')).toBeVisible();
		expect(screen.getByText(schemaFixture().id)).toBeVisible();
		expect(screen.getAllByText('This schema names no fields.')).toHaveLength(2);
		expect(screen.queryByRole('table')).toBeNull();
		expect(screen.getByRole('link', { name: 'Version history' })).toHaveAttribute(
			'href',
			'/schemas?organization=helio&name=space-weather'
		);
	});

	it('starts a new organization version from the latest publication even on a historical page', () => {
		show({ roles: [orgAdmin], historical: true });
		expect(screen.getByRole('link', { name: 'Latest v3' })).toHaveAttribute(
			'href',
			'/schemas/' + NEWEST + '?organization=helio'
		);
		expect(screen.getByText('New version starts from v3.')).toBeVisible();
		expect(screen.getByRole('link', { name: 'New version' })).toHaveAttribute(
			'href',
			'/manage/schema?org=helio&series=space-weather'
		);
		expect(screen.getByRole('link', { name: 'New schema' })).toHaveAttribute(
			'href',
			'/manage/schema?org=helio'
		);
	});

	it('offers a platform administrator the shared series without an organization', () => {
		show({ platform: true, roles: [platformAdmin] });
		expect(screen.getByRole('link', { name: 'New version' })).toHaveAttribute(
			'href',
			'/manage/schema?series=space-weather'
		);
	});

	it.each([
		{ platform: true, roles: [orgAdmin] },
		{ platform: false, roles: [{ ...orgAdmin, scope_id: 'other' }] },
		{ platform: false, roles: [catalogRole('catalog_admin')] },
		{ platform: false, roles: [] }
	])('hides publication controls outside the granted scope %#', (options) => {
		show(options);
		expect(screen.queryByRole('link', { name: 'New version' })).toBeNull();
		expect(screen.queryByRole('link', { name: 'New schema' })).toBeNull();
	});

	it('links exact uses to their Schema tabs and offers assignment to a catalog administrator', () => {
		const catalog = catalogPageData().catalog;
		const hit = {
			catalog: catalog.name,
			path: catalog.name,
			id: catalog.id,
			kind: 'catalog',
			title: '',
			excerpt: '',
			reason: '',
			state: ''
		};
		show({
			roles: [catalogRole('catalog_admin')],
			historical: true,
			uses: {
				items: [hit, { ...hit, id: 'pin', kind: 'collection', path: 'heliophysics.fields.probe' }],
				next_cursor: null,
				drafts_allowed: true,
				suggestion: null
			}
		});
		expect(screen.getByText(/These records use space-weather v2/)).toBeVisible();
		expect(screen.getByRole('link', { name: 'heliophysics' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics/schema'
		);
		expect(screen.getByRole('link', { name: 'heliophysics.fields.probe' })).toHaveAttribute(
			'href',
			'/catalogs/heliophysics/collections/fields.probe/schema'
		);
		expect(screen.getByRole('link', { name: 'Change assignment' })).toHaveAttribute(
			'href',
			'/manage/assign?catalog=heliophysics'
		);
	});

	it('directs an administrator to a separate assignment when the latest version has no visible uses', () => {
		show({
			roles: [orgAdmin],
			uses: { items: [], next_cursor: null, drafts_allowed: true, suggestion: null }
		});
		expect(screen.getByRole('link', { name: 'Choose a catalog' })).toHaveAttribute(
			'href',
			'/orgs/helio'
		);
		expect(screen.queryByRole('link', { name: 'Change assignment' })).toBeNull();
	});
});
it('links immutable asset descriptions using this schema through a mapping', () => {
	const hit = {
		catalog: 'sun',
		path: 'sun.fields.wind',
		id: NEWEST,
		kind: 'asset',
		asset_kind: 'icechunk',
		level: 'Raw',
		title: '',
		excerpt: '',
		reason: '',
		state: ''
	};
	show({ uses: { items: [hit], next_cursor: null, drafts_allowed: false, suggestion: null } });
	expect(screen.getByRole('link', { name: hit.path })).toHaveAttribute('href', '/assets/' + NEWEST);
	expect(screen.getByText('Icechunk · Raw')).toBeVisible();
});
