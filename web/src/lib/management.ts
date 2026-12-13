import type { Role, RoleScope, SchemaPreview } from '$api/types';
import type { Capabilities } from './capabilities';
import type { SchemaView } from './schema-view';

export const tasks = {
	organization: [
		'New organization',
		'Create organization',
		'An organization owns catalogs and sets access for its members.'
	],
	catalog: [
		'New catalog',
		'Create catalog',
		'Create a catalog in this organization. Add a namespace before creating a collection.'
	],
	namespace: [
		'New namespace',
		'Create namespace',
		'Group related collections or create a parent for other namespaces.'
	],
	policy: [
		'Namespace settings',
		'Save changes',
		'This setting applies only to this namespace. Child namespaces keep their own settings.'
	],
	collection: [
		'New collection',
		'Create draft',
		'Contributors can work on the draft. Readers can see it after activation.'
	],
	activate: [
		'Activate collection',
		'Activate collection',
		'The service checks the metadata against the schema. Activation makes this collection visible to readers.'
	],
	metadata: [
		'Update metadata fields',
		'Save fields',
		'Enter only the fields to change. Omitted fields stay unchanged. Use null to remove a field. Arrays replace existing arrays.'
	],
	schema: [
		'New schema',
		'Review version',
		'Create the first version of a named schema. Review its rules before you publish.'
	],
	assign: [
		'Assign catalog schema',
		'Preview impact',
		'See how a new version affects collections before assigning it. Pinned rules still apply alongside the catalog schema.'
	],
	pin: [
		'Collection schema',
		'Save schema',
		'Pin an additional version or follow the catalog alone. The catalog rules always apply.'
	],
	override: [
		'Schema override',
		'Save override',
		'Set additional rules for this collection. An empty document field removes the override.'
	],
	access: [
		'Change access',
		'Apply change',
		'Change one direct role assignment. Inherited roles stay in effect.'
	]
} as const;
export type Task = keyof typeof tasks;
export interface Location {
	org?: string;
	series?: string;
	catalog?: string;
	path?: string;
	identifier?: string;
}

/** Only bounded text and safe view models cross the server form boundary. */
export interface SchemaDraft {
	id: string;
	name: string;
	version: number;
	parent: string;
	document: string | null;
}

export type PublicationReview = Omit<SchemaPreview, 'resolved'> & { resolved: SchemaView };

export const roleLabels: Record<Role, string> = {
	platform_admin: 'Platform admin',
	org_admin: 'Organization admin',
	catalog_admin: 'Catalog admin',
	contributor: 'Contributor',
	reader: 'Reader'
};

/** Restrict role choices to the active assignment mode and the manager's scope. */
export function grantRoles(allowed: Capabilities, mode: string, scope: RoleScope): Role[] {
	if (mode !== 'directory' && mode !== 'internal' && mode !== 'oidc_groups') return [];
	if (scope === 'platform') return allowed.platformAdmin ? ['platform_admin'] : [];
	const roles: Role[] = [];
	if (scope === 'organization' && allowed.platformAdmin) roles.push('org_admin');
	if ((scope === 'catalog' || mode === 'directory') && allowed.administerOrganization)
		roles.push('catalog_admin');
	if (
		scope === 'organization'
			? allowed.administerOrganization
			: allowed.administerCatalog && mode === 'directory'
	)
		roles.push('contributor', 'reader');
	return roles;
}

/** Return only assignments the manager can change here. Older APIs omit the directory mode. */
export function grantOptions(
	allowed: Capabilities,
	mode = 'directory',
	scope: RoleScope,
	declared = false
) {
	const roles = grantRoles(allowed, mode, scope);
	const sources: ('user' | 'group')[] = [];
	if (roles.length) {
		if (mode !== 'oidc_groups') sources.push('user');
		if (mode !== 'internal' && !(scope === 'organization' && declared)) sources.push('group');
	}
	return { roles: sources.length ? roles : [], sources };
}
