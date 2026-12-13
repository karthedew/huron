import { expect, type Page } from '@playwright/test';
import { COOKIES, signIn, stack, test, webCookie } from './support/harness.ts';

/**
 * The web serves the documentation build at `/docs` to anyone (src/lib/server/docs.ts). These
 * tests run against `npm run docs:build`'s output, or against the unit tests' stand-in
 * (`HURON_E2E_DOCS_DIR=src/lib/testing/docs`). Search and navigation need the full build.
 */
const STAND_IN = /src[/\\]lib[/\\]testing[/\\]docs\/?$/.test(stack.docsDir);

/** The CSP violations the page reports in its console, collected from now on. */
function policyViolations(page: Page): string[] {
	const violations: string[] = [];
	page.on('console', (message) => {
		if (/content security policy/i.test(message.text())) violations.push(message.text());
	});
	return violations;
}

/** The sources of one directive of a policy. */
function directive(policy: string, name: string): string[] {
	const found = policy
		.split(';')
		.map((part) => part.trim().split(/\s+/))
		.find(([directiveName]) => directiveName === name);
	return found?.slice(1) ?? [];
}

test('the documentation opens from the sign-in page, signed out, and sets no cookie', async ({
	page,
	context
}) => {
	const violations = policyViolations(page);
	await page.goto('/login');
	await page.getByRole('link', { name: 'Docs', exact: true }).click();
	await expect(page).toHaveURL('/docs/');
	await expect(page).toHaveTitle(/Datalake/);
	await expect(page.getByRole('heading', { level: 1, name: 'Datalake' })).toBeVisible();
	expect(await context.cookies()).toEqual([]);
	expect(violations).toEqual([]);
});

test('every documentation page and asset answers signed out; an unknown one is a 404', async ({
	page,
	context
}) => {
	const bare = await page.goto('/docs');
	expect(bare?.status()).toBe(200);
	await expect(page).toHaveURL('/docs/');

	await page.goto('/docs/reference/cli/checkout');
	await expect(page).toHaveURL('/docs/reference/cli/checkout/');
	await expect(page.getByRole('heading', { level: 1, name: 'datalake checkout' })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Arguments' })).toBeVisible();
	await expect(page.getByRole('cell', { name: 'IDENTIFIER', exact: true })).toBeVisible();

	const missing = await page.goto('/docs/reference/cli/nowhere/');
	expect(missing?.status()).toBe(404);
	await expect(page).toHaveTitle(/404/);

	const traversal = await page.request.get('/docs/..%2F..%2Fpackage.json');
	expect(traversal.status()).toBe(404);
	expect(await traversal.text()).not.toContain('"name": "huron-web"');
	expect(await context.cookies()).toEqual([]);
});

test('the documentation search finds a CLI command and opens its reference page', async ({
	page
}) => {
	test.skip(STAND_IN, 'the stand-in build has no search index');
	const violations = policyViolations(page);
	await page.goto('/docs/');
	await page.getByRole('button', { name: 'Search' }).click();
	const dialog = page.getByRole('dialog', { name: 'Search' });
	await dialog.getByPlaceholder('Search').fill('checkout');
	const result = dialog.locator('a[href^="/docs/reference/cli/checkout/"]').first();
	await expect(result).toBeVisible();
	await result.click();
	await expect(page).toHaveURL(/\/docs\/reference\/cli\/checkout\/(#.*)?$/);
	await expect(page.getByRole('heading', { level: 1, name: 'datalake checkout' })).toBeVisible();
	// The search compiles Pagefind's WebAssembly and the pages run their inline scripts.
	expect(violations).toEqual([]);
});

test('the public guides follow the same collection from the CLI to the web', async ({
	page,
	context
}) => {
	test.skip(STAND_IN, 'the stand-in build has no guides');
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/docs/');
	await page.getByRole('link', { name: 'CLI quickstart', exact: true }).click();
	const main = page.getByRole('main');
	await expect(main).toContainText('datalake org');
	await expect(main).toContainText('datalake -o json get meta');
	const commands = main.locator('pre').filter({ hasText: ' checkout ' }).first();
	const [checkout] = (await commands.innerText()).split('\n');
	expect(checkout).toMatch(/^datalake --catalog (\S+) checkout \1\.\S+/);
	expect(await commands.evaluate((block) => block.scrollWidth <= block.clientWidth)).toBe(true);
	await main.getByRole('link', { name: 'Open the same collection in the web app' }).click();
	await expect(main).toContainText(checkout);
	await expect(main).toContainText('Select this collection');
	await page.goto('/docs/concepts/search/#the-path-of-a-search');
	const paths = page.getByRole('img', { name: /Ranked search uses one request/ });
	await expect
		.poll(() => paths.evaluate((image: HTMLImageElement) => image.naturalWidth))
		.toBeGreaterThan(0);
	expect(await context.cookies()).toEqual([]);
});

test('the docs sidebar stays available on the system maps', async ({ page }) => {
	test.skip(STAND_IN, 'the stand-in build has no system maps');
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/docs/concepts/architecture/#deployment');
		await page.getByRole('link', { name: 'Explore the scaled deployment' }).click();
		await expect(page).toHaveURL('/docs/maps/#deployment');
		await expect(
			page.getByRole('heading', { name: 'What changes when Huron scales?' })
		).toBeVisible();
		if (width === 390) await page.getByRole('button', { name: 'Menu', exact: true }).click();
		await page.getByRole('link', { name: 'CLI quickstart', exact: true }).click();
		await expect(page).toHaveURL('/docs/guides/cli-quickstart/');
	}
});

test('signed-out visitors can explore the system maps on a phone', async ({ page, context }) => {
	test.skip(STAND_IN, 'the stand-in build has no system maps');
	const violations = policyViolations(page);
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto('/docs/');
	await page.getByRole('link', { name: 'System maps', exact: true }).click();
	await expect(page).toHaveURL('/docs/maps/');
	const main = page.getByRole('main');
	async function expectMap(name: RegExp) {
		const image = main.getByRole('img', { name });
		await image.scrollIntoViewIfNeeded();
		await expect
			.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth))
			.toBeGreaterThan(0);
		expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
			390
		);
	}

	await main.getByRole('button', { name: 'Directory owner', exact: true }).click();
	await expect(main.getByText(/writable NFS mount/)).toBeVisible();
	await main.getByRole('button', { name: 'Lake operations', exact: true }).click();
	await expect(main.getByText(/The lake applies access rules/)).toBeVisible();
	const map = main.getByRole('img', { name: /^Huron clients/ });
	await main.getByRole('button', { name: 'Zoom in' }).click();
	expect((await map.boundingBox())?.width).toBeGreaterThan(390);
	await expect(main.getByRole('button', { name: 'Lake operations' })).toBeInViewport();
	await main.getByRole('button', { name: 'Fit map' }).click();
	expect((await map.boundingBox())?.width).toBeLessThan(390);
	await expectMap(/^Huron clients/);

	await main.getByRole('link', { name: 'Deployment', exact: true }).click();
	await expect(page).toHaveURL('/docs/maps/#deployment');
	await main.getByRole('button', { name: 'Index workers', exact: true }).click();
	await expect(main.getByText(/Workers claim jobs/)).toBeVisible();
	await expectMap(/^Helm deploys/);

	await main.getByRole('link', { name: 'Code dependencies', exact: true }).click();
	await expect(page).toHaveURL('/docs/maps/#code');
	await expectMap(/^Python dependencies/);
	await expectMap(/^Web dependencies/);
	expect(await context.cookies()).toEqual([]);
	expect(violations).toEqual([]);
});

test('visitors can step through a request, pause playback and check rollout limits', async ({
	page,
	context
}) => {
	test.skip(STAND_IN, 'the stand-in build has no architecture tour');
	const violations = policyViolations(page);
	await page.clock.install();
	await page.goto('/docs/tour/');
	const tour = page.getByRole('region', { name: 'Huron catalog requests' });
	await expect(tour).toContainText('Step 1 of 5');
	await tour.getByRole('button', { name: 'Play' }).click();
	await page.clock.fastForward(6100);
	await expect(tour).toContainText('Step 2 of 5');
	await tour.getByRole('button', { name: 'Pause' }).click();
	await page.clock.fastForward(6100);
	await expect(tour).toContainText('Step 2 of 5');
	await tour.getByRole('button', { name: 'Publish metadata' }).click();
	await expect(tour.getByRole('listitem')).toContainText('If-Match');
	await tour.getByRole('button', { name: 'Next' }).click();
	await expect(tour.getByRole('listitem')).toContainText('checks write access');
	await tour.getByRole('button', { name: 'Back' }).click();
	await expect(tour).toContainText('Step 1 of 3');
	await tour.getByRole('button', { name: 'Download a file' }).click();
	for (let step = 1; step < 5; step++) await tour.getByRole('button', { name: 'Next' }).click();
	await expect(tour.getByRole('listitem')).toContainText('read-only mount');
	await expect(tour.getByRole('button', { name: 'Next' })).toBeDisabled();
	await tour.getByRole('link', { name: /File reader/ }).click();
	await expect(page.getByText(/applications\/storage\/reader.py:78/)).toBeVisible();
	await page.getByRole('link', { name: 'Back to map' }).click();
	await expect(tour.getByRole('button', { name: 'Download a file' })).toBeInViewport();

	await page.getByRole('link', { name: 'Calculate a rollout budget' }).click();
	const result = page.getByRole('status');
	await expect(result).toContainText('118 of 120');
	await page.getByLabel('Maximum API pods').fill('7');
	await expect(result).toContainText('14 over budget');
	await page.getByLabel('Workers (0 disables)').fill('0');
	await expect(result).toContainText('131 of 120');
	await page.getByLabel('Server limit').fill('131');
	await expect(result).toContainText('0 spare');
	await page.getByLabel('Pool per pod').fill('');
	await expect(result).toContainText('Use whole numbers');
	await page.getByRole('button', { name: 'Reset example' }).click();
	await expect(result).toContainText('2 spare');
	expect(await context.cookies()).toEqual([]);
	expect(violations).toEqual([]);
});

test('the system maps and request paths remain readable without scripts', async ({ browser }) => {
	test.skip(STAND_IN, 'the stand-in build has no architecture tour');
	const page = await browser.newPage({ javaScriptEnabled: false });
	try {
		await page.goto(`${stack.webOrigin}/docs/maps/`);
		const main = page.getByRole('main');
		await expect(main.getByRole('button', { name: 'Zoom in' })).toHaveCount(0);
		await expect(main.getByText(/The lake applies access rules/)).toBeVisible();
		await expect(main.getByText(/Workers claim jobs/)).toBeVisible();
		await expect(main.getByRole('img', { name: /^Web dependencies/ })).toBeVisible();
		await page.goto(`${stack.webOrigin}/docs/tour/`);
		const tour = page.getByRole('region', { name: 'Huron catalog requests' });
		await expect(tour.getByRole('button')).toHaveCount(0);
		await expect(tour.getByText('GET /api/v1/search', { exact: false })).toBeVisible();
		await expect(tour.getByText(/it sends the changes with If-Match/)).toBeVisible();
		await expect(tour.getByText(/read-only mount/)).toBeVisible();
	} finally {
		await page.close();
	}
});

test('operators can compare deployment presets and search the YAML reference before sign-in', async ({
	page,
	context
}) => {
	test.skip(STAND_IN, 'the stand-in build has no deployment guides or search index');
	const violations = policyViolations(page);
	await page.goto('/docs/');
	await page.getByRole('link', { name: 'Deployment presets', exact: true }).click();
	await expect(page).toHaveURL('/docs/administration/deployment-presets/');
	for (const preset of ['minimal', 'standard', 'full']) {
		await expect(page.getByRole('main')).toContainText(preset + '.yaml');
	}
	await page.getByRole('button', { name: 'Search' }).click();
	const dialog = page.getByRole('dialog', { name: 'Search' });
	await dialog.getByPlaceholder('Search').fill('config.groups_pointer');
	const result = dialog.locator('a[href^="/docs/administration/site-yaml/"]').first();
	await expect(result).toBeVisible();
	await result.click();
	await expect(page).toHaveURL(/\/docs\/administration\/site-yaml\/(#.*)?$/);
	await expect(page.getByRole('main')).toContainText('datalake_name');
	await expect(page.getByRole('main')).toContainText('groups_pointer');
	expect(await context.cookies()).toEqual([]);
	expect(violations).toEqual([]);
});

test('the documentation header links back to the web, also as an icon on narrow screens', async ({
	page
}) => {
	test.skip(STAND_IN, 'the stand-in build has no Starlight header');
	const violations = policyViolations(page);
	await page.goto('/docs/');
	const link = page.getByRole('banner').getByRole('link', { name: 'Catalog', exact: true });
	await expect(link).toBeVisible();
	await expect(link).toHaveAttribute('href', '/');
	await expect(link).toContainText('Catalog');

	// Signed out, the web's home goes through sign-in.
	await link.click();
	await expect(page.getByRole('heading', { name: 'Sign in to Datalake' })).toBeVisible();

	// On a phone the link stays in the header, with its icon only and its name kept: on the splash
	// home page, which has no menu, and on a page with a sidebar.
	await page.setViewportSize({ width: 390, height: 800 });
	for (const path of ['/docs/', '/docs/getting-started/']) {
		await page.goto(path);
		const narrow = page.getByRole('banner').getByRole('link', { name: 'Catalog', exact: true });
		await expect(narrow).toBeVisible();
		await expect(narrow).toHaveAttribute('href', '/');
		await expect(narrow).toHaveText('');
		const box = await narrow.boundingBox();
		expect(box?.width).toBeGreaterThanOrEqual(24);
		expect(box?.height).toBeGreaterThanOrEqual(24);
	}
	expect(violations).toEqual([]);
});

test('the rest of the web stays behind sign-in', async ({ page }) => {
	for (const path of ['/catalogs', '/catalogs/heliophysics', '/docsx']) {
		await page.goto(path);
		await expect(page).toHaveURL(`/login?returnTo=${encodeURIComponent(path)}`);
		await expect(page.getByRole('heading', { name: 'Sign in to Datalake' })).toBeVisible();
	}
});

test('the documentation has its own policy, which only adds to script-src', async ({ request }) => {
	const docs = await request.get('/docs/');
	const login = await request.get('/login');
	const docsPolicy = docs.headers()['content-security-policy'] ?? '';
	const appPolicy = login.headers()['content-security-policy'] ?? '';
	for (const answer of [docs, login]) {
		expect(answer.headers()).toMatchObject({
			'x-content-type-options': 'nosniff',
			'x-frame-options': 'DENY',
			'referrer-policy': 'same-origin'
		});
	}

	const docsScripts = directive(docsPolicy, 'script-src');
	expect(docsScripts.slice(0, 2)).toEqual(["'self'", "'wasm-unsafe-eval'"]);
	expect(docsScripts.length).toBeGreaterThan(2);
	for (const source of docsScripts.slice(2)) expect(source).toMatch(/^'sha256-[\w+/]+=*'$/);
	expect(docsScripts).not.toContain("'unsafe-inline'");

	const appScripts = directive(appPolicy, 'script-src');
	expect(appScripts[0]).toBe("'self'");
	expect(appScripts).not.toContain("'wasm-unsafe-eval'");
	expect(appScripts.some((source) => source.startsWith("'sha256-"))).toBe(false);
	for (const name of ['default-src', 'object-src', 'base-uri', 'frame-ancestors', 'style-src']) {
		expect(directive(docsPolicy, name), name).toEqual(directive(appPolicy, name));
	}
});

test('a signed-in user reaches the documentation from the sidebar and a CLI hint, and stays signed in', async ({
	page,
	context
}) => {
	await signIn(page, 'erin');
	const session = await webCookie(context, COOKIES.session);
	if (session === undefined) throw new Error('the sign-in set no session cookie');

	await page.goto('/catalogs/heliophysics/collections/solar-wind.ace.mag-l2-2024/cli');
	await page
		.getByRole('region', { name: 'Select this collection' })
		.getByRole('link', { name: 'datalake checkout' })
		.click();
	await expect(page).toHaveURL('/docs/reference/cli/checkout/');
	await expect(page.getByRole('heading', { level: 1, name: 'datalake checkout' })).toBeVisible();

	await page.goto('/');
	await page
		.getByRole('complementary', { name: 'Sidebar' })
		.getByRole('link', { name: 'Docs' })
		.click();
	await expect(page).toHaveURL('/docs/');

	// Still signed in: the shell answers, not the sign-in page.
	await page.goto('/account');
	await expect(page).toHaveURL('/account');
	expect((await webCookie(context, COOKIES.session))?.value).toBe(session.value);
});
