import { ORGANIZATION_ROLES, type Catalog, type RoleGrant } from '$api/types';
import type { Named } from './names';
import { visibleOrganization } from './organizations';

/** Actions available to the signed-in user. The API checks each request independently. */
export interface Capabilities {
	contribute: boolean;
	administerCatalog: boolean;
	administerOrganization: boolean;
	platformAdmin: boolean;
}

export interface CapabilityScope {
	/** The catalog's id. */
	catalogId?: string;
	/** The id of the organization (of the catalog), looked up in the visible organizations. */
	organizationId?: string;
}

/**
 * Capabilities from the user's roles (`whoami`). Each role includes the ones below it:
 * `platform_admin` everything, `org_admin` its organization's catalogs, `catalog_admin` and
 * `contributor` one catalog, or every catalog of an organization when granted on it.
 */
export function capabilities(
	roles: readonly RoleGrant[],
	{ catalogId, organizationId }: CapabilityScope = {}
): Capabilities {
	const holds = (role: string, scope: string, scopeId: string | null | undefined) =>
		scopeId !== undefined &&
		roles.some(
			(grant) => grant.role === role && grant.scope === scope && grant.scope_id === scopeId
		);
	const platformAdmin = holds('platform_admin', 'platform', null);
	const administerOrganization =
		platformAdmin || holds('org_admin', 'organization', organizationId);
	/** A catalog role, granted on the catalog or on its organization. */
	const inCatalog = (role: string) =>
		holds(role, 'catalog', catalogId) || holds(role, 'organization', organizationId);
	const administerCatalog = administerOrganization || inCatalog('catalog_admin');
	const contribute = administerCatalog || inCatalog('contributor');
	return { contribute, administerCatalog, administerOrganization, platformAdmin };
}

/** A catalog grant makes its owner visible, but only an enclosing grant allows its Access tab. */
export function canReadOrganizationGrants(
	roles: readonly RoleGrant[],
	organizationId: string | undefined
): boolean {
	return (
		capabilities(roles).platformAdmin ||
		(organizationId !== undefined &&
			roles.some(
				(grant) =>
					grant.scope === 'organization' &&
					grant.scope_id === organizationId &&
					ORGANIZATION_ROLES.some((role) => role === grant.role)
			))
	);
}

/**
 * The capabilities of the user's roles in a catalog: its own id, and its organization's, looked
 * up by name among the organizations the user can see (an organization admin of one they cannot
 * see is none of its).
 */
export function catalogCapabilities(
	roles: readonly RoleGrant[],
	catalog: Pick<Catalog, 'id' | 'organization'>,
	organizations: ReadonlyArray<Named & { id: string }>
): Capabilities {
	const owner = visibleOrganization(catalog.organization, organizations);
	return capabilities(roles, { catalogId: catalog.id, organizationId: owner?.id });
}
