import { describe, expect, it } from 'vitest';
import { capabilities } from './capabilities';
import { grantRoles } from './management';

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
});
