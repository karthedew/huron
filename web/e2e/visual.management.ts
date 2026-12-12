import { expect } from '@playwright/test';
import { logOut, signIn, stack, test, VIEWPORTS, horizontalOverflow } from './support/harness.ts';
import { seed } from './support/seed.mjs';

test('visual review of management pages', async ({ page }) => {
	const dir = process.env.HURON_VISUAL_DIR;
	test.skip(!dir, 'Only capture layouts on demand');
	test.setTimeout(520000);
	await seed({ apiUrl: stack.apiUrl, issuer: stack.issuer });
	await signIn(page, 'alice');
	await page.goto('/schemas?organization=helio');
	const schemaLink = await page.getByRole('table').getByRole('link').first().getAttribute('href');
	if (!schemaLink) throw new Error('Missing schema details');
	const catalog = '/catalogs/heliophysics';
	const meta = catalog + '/collections/solar-wind.ace.mag-l2-2024/metadata';
	const ns = 'solar-wind.ace';
	const draft = ns + '.mag-l1-draft';
	const query = '?catalog=heliophysics';
	const record = query + '&identifier=' + draft;
	const pages: Record<string, string> = {
		emptyOrg: '/orgs/planetary',
		emptyCat: '/catalogs/' + (process.env.HURON_E2E_RAW === '1' ? 'emptycat' : 'heliophysics'),
		gettingStarted: '/docs/getting-started/',
		how: '/docs/concepts/how-huron-works/',
		roles: '/docs/concepts/access-and-roles/',
		architecture: '/docs/concepts/architecture/',
		searchGuide: '/docs/concepts/search/',
		configuration: '/docs/administration/configuration/',
		guide: '/docs/guides/user-guide/',
		cliStorage: '/docs/reference/cli/get/',
		cliAdmin: '/docs/reference/cli/adm/',
		search: '/search?organization=helio&q=solar',
		discover: '/search/all?organization=helio&q=wind+solar',
		suggestions: '/catalogs/heliophysics',
		home: '/',
		account: '/account',
		org: '/orgs/helio',
		orgaccess: '/orgs/helio/access',
		orgedit: '/orgs/helio/settings',
		cataccess: catalog + '/access',
		catschema: catalog + '/schema',
		namespace: catalog + '/namespaces/' + ns,
		draft: catalog + '/collections/' + draft,
		collectionschema: catalog + '/collections/' + draft + '/schema',
		registry: '/schemas?organization=helio',
		version: schemaLink,
		changes: schemaLink + '&view=changes',
		uses: schemaLink + '&view=uses',
		createorg: '/manage/organization',
		createcatalog: '/manage/catalog?org=helio',
		createns: '/manage/namespace' + query,
		policy: '/manage/policy' + query + '&path=' + ns,
		createcollection: '/manage/collection' + query + '&path=' + ns,
		activate: '/manage/activate' + record,
		fields: '/manage/metadata' + record,
		publish: '/manage/schema?org=helio',
		assign: '/manage/assign' + query,
		pin: '/manage/pin' + record,
		override: '/manage/override' + record,
		access: '/manage/access?org=helio',
		catalog,
		metadata: meta,
		settings: catalog + '/settings',
		edit: meta + '/edit'
	};
	if (process.env.HURON_E2E_RAW === '1') {
		await page.goto('/catalogs/surface/collections/fields.run');
		const files = await page.getByRole('link', { name: 'Files', exact: true }).getAttribute('href');
		if (!files) throw new Error('Missing files link');
		pages.files = files;
		pages.rawCollection = '/catalogs/surface/collections/fields.run';
		pages.rawCatalog = '/catalogs/surface';
		pages.rawNamespace = '/catalogs/surface/namespaces/fields';
		pages.rawOrg = '/orgs/surface';
		await page.goto('/orgs/surface');
		const connection = await page
			.getByRole('link', { name: 'Storage', exact: true })
			.getAttribute('href');
		if (!connection) throw new Error('Missing storage link');
		pages.storage = connection;
		await page.goto('/orgs/water');
		const binding = await page
			.getByRole('link', { name: 'Storage', exact: true })
			.getAttribute('href');
		if (!binding) throw new Error('Missing binding link');
		pages.binding = binding;
		await page.goto('/orgs/astro');
		const legacy = await page
			.getByRole('link', { name: 'Storage', exact: true })
			.getAttribute('href');
		if (legacy) pages.legacy = legacy;
	}
	if (process.env.HURON_VISUAL_PAGES?.includes('noAccess')) {
		pages.noAccess = '/';
		pages.noOrgs = '/orgs';
		pages.noSearch = '/search';
	}
	for (const [name, path] of Object.entries(pages)) {
		if (process.env.HURON_VISUAL_PAGES && !process.env.HURON_VISUAL_PAGES.split(',').includes(name))
			continue;
		if (name === 'noAccess') {
			await logOut(page);
			await signIn(page, 'mallory');
		}
		const photos: string[] = [];
		for (const theme of ['light', 'dark', 'contrast']) {
			await page.emulateMedia({
				colorScheme: theme === 'dark' ? 'dark' : 'light',
				forcedColors: theme === 'contrast' ? 'active' : 'none',
				reducedMotion: 'reduce'
			});
			for (const size of theme === 'contrast'
				? [VIEWPORTS.desktop]
				: [VIEWPORTS.phone, VIEWPORTS.tablet, { width: 1024, height: 900 }, VIEWPORTS.desktop]) {
				await page.setViewportSize(size);
				if (name === 'home') await page.context().clearCookies({ name: 'huron_org' });
				const response = await page.goto(path);
				expect(response?.ok(), path).toBeTruthy();
				await page.evaluate(() => document.fonts.ready.then(() => undefined));
				expect(await horizontalOverflow(page), name + ' ' + size.width).toBe(0);
				const control = page
					.locator('main .form-control,main .action-primary,main a.action')
					.first();
				if (await control.count()) await control.focus();
				if (name === 'suggestions' && size.width >= 768) {
					const field = page.getByRole('banner').getByRole('searchbox');
					await field.fill('solar');
					await expect(page.getByText('Top matches')).toBeVisible();
					await field.press('ArrowDown');
				}
				const file = dir + '/' + name + '-' + theme + '-' + size.width + '.png';
				const bytes = await page.screenshot({ path: file });
				photos.push(
					'<img style="width:' +
						Math.round(size.width * 0.22) +
						'px" src="data:image/png;base64,' +
						bytes.toString('base64') +
						'"/>'
				);
			}
		}
		const sheet = await page.context().newPage();
		await sheet.setViewportSize({ width: 823, height: 620 });
		await sheet.setContent(
			'<body style="margin:0;background:#ccc">' +
				[photos.slice(0, 4), photos.slice(4, 8), photos.slice(8)]
					.map(
						(row) =>
							'<div style="margin-bottom:6px;display:flex;align-items:start;gap:4px">' +
							row.join('') +
							'</div>'
					)
					.join('') +
				'</body>'
		);
		await sheet.screenshot({ path: dir + '/' + name + '.png' });
		await sheet.close();
	}
});
