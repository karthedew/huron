import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import CliHint from './CliHint.svelte';

const COMMAND = 'datalake create catalog <name> --org helio';
const READ_ONLY = 'Run this command in a terminal with the datalake CLI.';

function withClipboard(writeText: (text: string) => Promise<void>) {
	Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
}

afterEach(() => {
	Reflect.deleteProperty(navigator, 'clipboard');
	vi.useRealTimers();
});

/** Render, then let the mount effect decide between the copy button and the field. */
async function show(command = COMMAND) {
	render(CliHint, { props: { title: 'Create a catalog', command } });
	await tick();
}

describe('CliHint', () => {
	it('shows the command with a copy button where the browser has a clipboard', async () => {
		const writeText = vi.fn(() => Promise.resolve());
		withClipboard(writeText);
		await show();
		const hint = screen.getByRole('region', { name: 'Create a catalog' });
		expect(hint.querySelector('pre code')?.textContent).toBe(COMMAND);
		expect(screen.getByText(READ_ONLY)).toBeInTheDocument();
		const status = screen.getByRole('status');
		expect(status.textContent).toBe('');

		await fireEvent.click(screen.getByRole('button', { name: 'Copy: Create a catalog' }));
		expect(writeText).toHaveBeenCalledWith(COMMAND);
		expect(status).toHaveTextContent('Copied');
	});

	it('clears the confirmation after a few seconds', async () => {
		vi.useFakeTimers();
		withClipboard(() => Promise.resolve());
		await show();
		await fireEvent.click(screen.getByRole('button', { name: 'Copy: Create a catalog' }));
		expect(screen.getByRole('status')).toHaveTextContent('Copied');
		await vi.advanceTimersByTimeAsync(4000);
		expect(screen.getByRole('status').textContent).toBe('');
	});

	it('says so when copying fails', async () => {
		withClipboard(() => Promise.reject(new Error('denied')));
		await show();
		await fireEvent.click(screen.getByRole('button', { name: 'Copy: Create a catalog' }));
		expect(screen.getByRole('status')).toHaveTextContent(
			"Couldn't copy; select the command instead."
		);
	});

	it('keeps each word of the command whole, and the text the command', async () => {
		withClipboard(() => Promise.resolve());
		const first = 'datalake --catalog helio create namespace helio.<name> --allow-collections';
		const command = `${first}\ndatalake --catalog helio adm grant reader helio-readers`;
		await show(command);
		const code = screen.getByRole('region', { name: 'Create a catalog' }).querySelector('pre code');
		expect(code?.textContent).toBe(command);
		const lines = [...(code?.children ?? [])];
		expect(lines.map((line) => line.textContent)).toEqual([
			`${first}\n`,
			'datalake --catalog helio adm grant reader helio-readers'
		]);
		// What a line wraps onto starts further in than the next line does.
		for (const line of lines) expect(line).toHaveClass('block', 'pl-hang', '-indent-hang');
		const words = lines.flatMap((line) => [...line.children]);
		expect(words.map((word) => word.textContent)).toEqual(command.split(/[ \n]/));
		// A word moves to the next line whole; only one wider than the block breaks inside.
		for (const word of words) expect(word).toHaveClass('inline-block', 'max-w-full', 'indent-0');
	});

	it('offers a field that selects itself without a clipboard, one row per command', async () => {
		const command = 'datalake login\ndatalake whoami';
		await show(command);
		expect(screen.queryByRole('button')).not.toBeInTheDocument();
		const field = screen.getByRole('textbox', { name: 'Create a catalog' });
		expect(field).toHaveAttribute('readonly');
		expect(field).toHaveValue(command);
		// A field cannot indent what wraps: a long command scrolls sideways instead of wrapping
		// into a line that would read as a command of its own.
		expect(field).toHaveAttribute('wrap', 'off');
		expect(field).toHaveAttribute('rows', '2');
		await fireEvent.focus(field);
		expect(field).toHaveProperty('selectionStart', 0);
		expect(field).toHaveProperty('selectionEnd', command.length);
	});

	it('shows the wrapped command where the hint is narrow and the field where it is wide', async () => {
		// Without a clipboard: a narrow field would cut each command off at its edge.
		await show('datalake login\ndatalake whoami');
		const hint = screen.getByRole('region', { name: 'Create a catalog' });
		const block = hint.querySelector('pre');
		expect(block?.querySelector('code')?.textContent).toBe('datalake login\ndatalake whoami');
		expect(block).toHaveClass('@md:hidden');
		expect(screen.getByRole('textbox', { name: 'Create a catalog' })).toHaveClass(
			'hidden',
			'@md:block'
		);
	});

	it('draws the code block alone, with neither class, where the browser has a clipboard', async () => {
		withClipboard(() => Promise.resolve());
		await show();
		expect(screen.queryByRole('textbox')).toBeNull();
		expect(document.querySelector('pre')).not.toHaveClass('@md:hidden');
	});

	it("links each command's reference page in the documentation, once each", async () => {
		withClipboard(() => Promise.resolve());
		await show(
			'datalake --catalog helio checkout helio.a.b\ndatalake --catalog helio edit meta helio.a.b\ndatalake --catalog helio checkout helio.a.c'
		);
		const hint = screen.getByRole('region', { name: 'Create a catalog' });
		const links = within(hint).getAllByRole('link');
		expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
			['datalake checkout', '/docs/reference/cli/checkout/'],
			['datalake edit', '/docs/reference/cli/edit/']
		]);
		// SvelteKit has no route there: the browser loads the page itself.
		for (const link of links) expect(link).toHaveAttribute('data-sveltekit-reload');
		expect(hint).toHaveTextContent('Reference:');
	});

	it('links nothing when the hint runs no datalake command', async () => {
		withClipboard(() => Promise.resolve());
		await show('ls -l /projects/huron');
		expect(screen.queryByRole('link')).toBeNull();
		expect(screen.queryByText('Reference:')).toBeNull();
	});
});
