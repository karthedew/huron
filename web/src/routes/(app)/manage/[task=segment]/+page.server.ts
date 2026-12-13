import { managementView, applyManagement } from '$lib/server/management';
import type { Actions, PageServerLoad } from './$types';
export const load = managementView satisfies PageServerLoad;
export const actions = { save: applyManagement } satisfies Actions;
