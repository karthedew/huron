import type { Location } from './management';

/** A settings action always has a standalone form for direct links and browsers without scripts. */
export type ToolbarAction =
	| { edit: 'saveOrganization' | 'saveCatalog' | 'saveMetadata'; href: string }
	| ({
			task: 'catalog' | 'namespace' | 'collection' | 'policy' | 'metadata' | 'activate';
	  } & Location);
