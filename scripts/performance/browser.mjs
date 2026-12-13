// Chromium uses the same synthetic issuer, server and expected paths as the HTTP generator.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { performance } from 'node:perf_hooks';
const require = createRequire(new URL('../../web/package.json', import.meta.url));
const { chromium } = require('@playwright/test');
const { web, accounts, repeats } = JSON.parse(readFileSync(0, 'utf8'));
const origin = new URL(web);
if (origin.hostname !== '127.0.0.1' || origin.protocol !== 'http:') {
	throw new Error('Use a private loopback stack');
}
const browser = await chromium.launch({ headless: true });
const journeys = [];
const logins = [];
let requests = 0, pending = 0, peak = 0;
const started = performance.now();
try {
	await Promise.all(accounts.map(async ({ user, paths, role }, index) => {
		const page = await browser.newPage({ baseURL: web });
		page.on('request', () => { requests++; peak = Math.max(peak, ++pending); });
		page.on('requestfinished', () => pending--);
		page.on('requestfailed', () => pending--);
		await page.waitForTimeout(3500 * index / accounts.length);
		const login = performance.now();
		await page.goto('/auth/login?returnTo=/orgs/survey');
		await page.getByRole('button', { name: user, exact: true }).click();
		await page.waitForURL(web + '/orgs/survey');
		const form = page.getByRole('banner').getByRole('search', { name: 'Site search' });
		const field = form.getByRole('searchbox');
		await field.waitFor();
		logins.push({ role, elapsed_ms: performance.now() - login });
		for (let i = 0; i < repeats; i++) {
			await page.keyboard.press('Control+k');
			const start = performance.now();
			await field.fill(i % 2 ? 'obse' : 'ob');
			await form.getByText('Top matches', {exact:true}).waitFor();
			const visible = performance.now();
			const links = await form.getByRole('link').allTextContents();
			if (links.length !== paths.length + 1 || paths.some((p, j) => !links[j].includes(p))) {
				throw new Error('Unexpected suggestion order or visibility');
			}
			const submit = performance.now();
			await form.getByRole('link', {name:'Search all object types'}).click();
			await page.getByRole('main').getByText(paths[0], {exact:true}).first().waitFor();
			journeys.push({ role, suggestion_ms: visible - start, search_ms: performance.now() - submit });
			await page.goto('/orgs/survey');
		}
		const response = await page.request.post('/logout', { headers: {origin: web}, maxRedirects: 0 });
		if (response.status() !== 303) throw new Error('Logout failed');
		await page.context().close();
	}));
	console.log(JSON.stringify({ logins, journeys, peak, requests, seconds: (performance.now() - started) / 1000 }));
} finally {
	await browser.close();
}
