import { render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { PageData } from './$types';
import Page from './+page.svelte';

vi.mock('$app/state', () => import('$lib/testing/app-state.svelte'));
const environment = vi.hoisted((): Record<string, string> => ({}));
vi.mock('$env/dynamic/public', () => ({ env: environment }));

afterEach(() => {
	delete environment.PUBLIC_DATALAKE_NAME;
});

function show(data: Partial<PageData> = {}) {
	return render(Page, {
		props: {
			data: { returnTo: '/', status: null, error: null, ...data },
			params: {},
			form: undefined
		}
	});
}

describe('login page', () => {
	it('explains Datalake and offers the company sign-in', () => {
		show();
		expect(
			screen.getByRole('heading', { level: 1, name: 'Sign in to Datalake' })
		).toBeInTheDocument();
		expect(screen.getByText('Browse and manage raw scientific data.')).toBeInTheDocument();
		for (const text of [
			'Browse catalogs, namespaces and collections',
			'Search metadata across your organization',
			'See who can read each catalog',
			'Browse catalogs and manage collection metadata with your team.'
		]) {
			expect(screen.getByText(text)).toBeInTheDocument();
		}
		const signIn = screen.getByRole('link', { name: 'Sign in with your company account' });
		expect(signIn).toHaveAttribute('href', '/auth/login');
		expect(signIn).toHaveAttribute('data-sveltekit-reload');
		expect(screen.queryByRole('alert')).not.toBeInTheDocument();
		expect(screen.queryByRole('status')).not.toBeInTheDocument();
	});

	it('uses the deployment name throughout sign-in and keeps punctuation as text', () => {
		environment.PUBLIC_DATALAKE_NAME = 'Oceans & Ice';
		show({ error: 'token_rejected' });
		expect(document.title).toBe('Sign in · Oceans & Ice');
		expect(screen.getByRole('heading', { name: 'Sign in to Oceans & Ice' })).toBeInTheDocument();
		expect(screen.getByRole('alert')).toHaveTextContent("Oceans & Ice didn't accept this sign-in.");
		expect(screen.getByRole('link', { name: 'Docs' }).parentElement).toHaveTextContent(
			'datalake CLI'
		);
		expect(screen.getAllByText('Oceans & Ice')).toHaveLength(2);
	});

	it('links the public documentation, which the browser loads itself', () => {
		show();
		const docs = screen.getByRole('link', { name: 'Docs' });
		expect(docs).toHaveAttribute('href', '/docs/');
		expect(docs).toHaveAttribute('data-sveltekit-reload');
		expect(docs.parentElement).toHaveTextContent('no sign-in needed');
	});

	it('keeps the return path in the sign-in link', () => {
		show({ returnTo: '/orgs/helio?x=1' });
		expect(screen.getByRole('link', { name: 'Sign in with your company account' })).toHaveAttribute(
			'href',
			'/auth/login?returnTo=%2Forgs%2Fhelio%3Fx%3D1'
		);
	});

	it.each([
		['signed-out', "You've signed out.", 'lucide-circle-check'],
		['expired', 'Your session ended. Sign in again to continue.', 'lucide-clock']
	] as const)('shows the %s status', (status, text, icon) => {
		show({ status });
		const line = screen.getByRole('status');
		expect(line).toHaveTextContent(text);
		expect(line.querySelector('svg')).toHaveClass(icon);
	});

	it.each([
		['state_mismatch', 'That sign-in expired or was already used.'],
		['idp_error', "The company sign-in didn't complete."],
		['idp_unavailable', "The company sign-in service isn't responding."],
		['token_rejected', "Datalake didn't accept this sign-in."],
		['groups_unavailable', "Datalake couldn't read your groups."],
		['service_unavailable', "Datalake isn't responding."],
		['config', "Sign-in isn't set up correctly. Contact your Datalake administrator."]
	] as const)('shows the %s error with Try again', (error, text) => {
		show({ error, returnTo: '/orgs/helio' });
		const alert = screen.getByRole('alert');
		expect(alert).toHaveTextContent(text);
		const retry = screen.getByRole('link', { name: 'Try again' });
		expect(retry).toHaveAttribute(
			'href',
			'/auth/login?returnTo=%2Forgs%2Fhelio' + (error === 'token_rejected' ? '&reauth=1' : '')
		);
		expect(retry).toHaveAttribute('data-sveltekit-reload');
	});
});
