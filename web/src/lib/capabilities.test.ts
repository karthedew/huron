import { describe, expect, it } from 'vitest';
import type { RoleGrant } from '$api/types';
import { canReadOrganizationGrants, capabilities } from './capabilities';

const CATALOG = 'catalog-1';
const ORGANIZATION = 'organization-1';
const NONE = {
	contribute: false,
	administerCatalog: false,
	administerOrganization: false,
	platformAdmin: false
};

const grant = (role: string, scope: string, scopeId: string | null): RoleGrant => ({
	role,
	scope,
	scope_id: scopeId
});

describe('capabilities', () => {
	it('grants nothing without roles', () => {
		expect(capabilities([], { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual(NONE);
	});

	it('grants everything to a platform admin, anywhere', () => {
		expect(capabilities([grant('platform_admin', 'platform', null)])).toEqual({
			contribute: true,
			administerCatalog: true,
			administerOrganization: true,
			platformAdmin: true
		});
	});

	it('lets an org admin administer the catalogs of that organization only', () => {
		const roles = [grant('org_admin', 'organization', ORGANIZATION)];
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual({
			contribute: true,
			administerCatalog: true,
			administerOrganization: true,
			platformAdmin: false
		});
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: 'other' })).toEqual(NONE);
		expect(capabilities(roles, { catalogId: CATALOG })).toEqual(NONE);
	});

	it('lets a catalog admin administer and contribute to that catalog', () => {
		const roles = [grant('catalog_admin', 'catalog', CATALOG)];
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual({
			...NONE,
			contribute: true,
			administerCatalog: true
		});
		expect(capabilities(roles, { catalogId: 'other' })).toEqual(NONE);
	});

	it('lets a contributor contribute to that catalog only', () => {
		const roles = [grant('contributor', 'catalog', CATALOG)];
		expect(capabilities(roles, { catalogId: CATALOG })).toEqual({ ...NONE, contribute: true });
		expect(capabilities(roles, { catalogId: 'other' })).toEqual(NONE);
	});

	it('lets a catalog admin of an organization administer every catalog of it', () => {
		const roles = [grant('catalog_admin', 'organization', ORGANIZATION)];
		const expected = { ...NONE, contribute: true, administerCatalog: true };
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual(
			expected
		);
		expect(capabilities(roles, { catalogId: 'other', organizationId: ORGANIZATION })).toEqual(
			expected
		);
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: 'other' })).toEqual(NONE);
		expect(capabilities(roles, { catalogId: CATALOG })).toEqual(NONE);
	});

	it('lets a contributor of an organization contribute to every catalog of it', () => {
		const roles = [grant('contributor', 'organization', ORGANIZATION)];
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual({
			...NONE,
			contribute: true
		});
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: 'other' })).toEqual(NONE);
	});

	it('grants nothing for reading or for roles at the wrong scope', () => {
		const roles = [
			grant('reader', 'catalog', CATALOG),
			grant('reader', 'organization', ORGANIZATION),
			grant('contributor', 'catalog', 'other'),
			grant('org_admin', 'catalog', CATALOG),
			grant('platform_admin', 'platform', ORGANIZATION),
			grant('platform_admin', 'organization', ORGANIZATION)
		];
		expect(capabilities(roles, { catalogId: CATALOG, organizationId: ORGANIZATION })).toEqual(NONE);
	});
});

describe('organization grant visibility', () => {
	it.each(['reader', 'contributor', 'catalog_admin', 'org_admin'])(
		'shows the matching organization to an organization-wide %s',
		(role) => {
			const roles = [grant(role, 'organization', ORGANIZATION)];
			expect(canReadOrganizationGrants(roles, ORGANIZATION)).toBe(true);
			expect(canReadOrganizationGrants(roles, 'other')).toBe(false);
			expect(canReadOrganizationGrants(roles, undefined)).toBe(false);
		}
	);

	it('lets a platform administrator inspect every organization', () => {
		const roles = [grant('platform_admin', 'platform', null)];
		expect(canReadOrganizationGrants(roles, ORGANIZATION)).toBe(true);
		expect(canReadOrganizationGrants(roles, undefined)).toBe(true);
	});

	it('hides organization grants for missing, catalog-only or malformed roles', () => {
		expect(canReadOrganizationGrants([], ORGANIZATION)).toBe(false);
		const roles = [
			grant('catalog_admin', 'catalog', CATALOG),
			grant('platform_admin', 'platform', CATALOG),
			grant('platform_admin', 'organization', ORGANIZATION),
			grant('unknown', 'organization', ORGANIZATION)
		];
		expect(canReadOrganizationGrants(roles, ORGANIZATION)).toBe(false);
	});
});
