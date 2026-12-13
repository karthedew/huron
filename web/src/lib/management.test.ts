import { describe, expect, it } from 'vitest';
import { capabilities } from './capabilities';
import { grantOptions, grantRoles } from './management';

describe('the role choices at each scope', () => {
	const platform = capabilities([{ role: 'platform_admin', scope: 'platform', scope_id: null }]);
	const org = capabilities([{ role: 'org_admin', scope: 'organization', scope_id: 'o' }], {
		organizationId: 'o'
	});
	const catalog = capabilities([{ role: 'catalog_admin', scope: 'catalog', scope_id: 'c' }], {
		catalogId: 'c'
	});
	for (const mode of ['oidc_groups', 'internal']) {
		it('limits assignments in ' + mode, () => {
			expect(grantRoles(platform, mode, 'platform')).toEqual(['platform_admin']);
			expect(grantRoles(platform, mode, 'organization')).toEqual([
				'org_admin',
				'contributor',
				'reader'
			]);
			expect(grantRoles(org, mode, 'platform')).toEqual([]);
			expect(grantRoles(org, mode, 'organization')).toEqual(['contributor', 'reader']);
			expect(grantRoles(org, mode, 'catalog')).toEqual(['catalog_admin']);
			expect(grantRoles(catalog, mode, 'catalog')).toEqual([]);
			expect(grantRoles(catalog, mode, 'organization')).toEqual([]);
			expect(grantRoles(capabilities([]), mode, 'catalog')).toEqual([]);
		});
	}
	it('retains existing grant scopes in directory deployments', () => {
		expect(grantRoles(catalog, 'directory', 'catalog')).toEqual(['contributor', 'reader']);
		expect(grantRoles(org, 'directory', 'organization')).toEqual([
			'catalog_admin',
			'contributor',
			'reader'
		]);
	});

	it.each([undefined, 'directory'])('accepts users and groups with mode %s', (mode) => {
		expect(grantOptions(platform, mode, 'platform')).toEqual({
			roles: ['platform_admin'],
			sources: ['user', 'group']
		});
		expect(grantOptions(catalog, mode, 'catalog', true)).toEqual({
			roles: ['contributor', 'reader'],
			sources: ['user', 'group']
		});
	});

	it('limits changes to a declared organization to user grants', () => {
		for (const mode of ['directory', 'internal']) {
			expect(grantOptions(org, mode, 'organization', true).sources).toEqual(['user']);
		}
		expect(grantOptions(org, 'oidc_groups', 'organization', true)).toEqual({
			roles: [],
			sources: []
		});
	});

	it.each([
		['oidc_groups', 'group'],
		['internal', 'user']
	])('offers only the active source and grantable roles in %s', (mode, source) => {
		expect(grantOptions(org, mode, 'catalog')).toEqual({
			roles: ['catalog_admin'],
			sources: [source]
		});
		expect(grantOptions(catalog, mode, 'catalog')).toEqual({ roles: [], sources: [] });
	});

	it.each(['', 'unknown'])('refuses to assign any role with unrecognized mode "%s"', (mode) => {
		for (const scope of ['platform', 'organization', 'catalog'] as const) {
			expect(grantRoles(platform, mode, scope)).toEqual([]);
			expect(grantOptions(platform, mode, scope)).toEqual({ roles: [], sources: [] });
		}
	});
});
