import { expect } from '@playwright/test';
import { signIn, stack, test, VIEWPORTS, horizontalOverflow } from './support/harness.ts';
import { seed } from './support/seed.mjs';

test('visual review of management pages', async ({ page }) => {
	const dir = process.env.HURON_VISUAL_DIR;
	test.skip(!dir, 'Only capture layouts on demand');
	test.setTimeout(240000);
	await seed({ apiUrl: stack.apiUrl, issuer: stack.issuer });
	await signIn(page, 'alice');
	const catalog = '/catalogs/heliophysics';
	const meta = catalog + '/collections/solar-wind.ace.mag-l2-2024/metadata';
	const pages: Record<string, string> = {
		catalog,
		metadata: meta,
		settings: catalog + '/settings',
		edit: meta + '/edit'
	};
	for (const [name, path] of Object.entries(pages)) {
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
				await page.goto(path, { waitUntil: 'networkidle' });
				expect(await horizontalOverflow(page), name + ' ' + size.width).toBe(0);
				if (['edit', 'settings'].includes(name))
					await page.locator('main input[type=text],main input.form-control').first().focus();
				const file = dir + '/' + name + '-' + theme + '-' + size.width + '.png';
				const bytes = await page.screenshot({ path: file });
				photos.push(
					'<img style="width:' +
						Math.round(size.width * 0.34) +
						'px" src="data:image/png;base64,' +
						bytes.toString('base64') +
						'"/>'
				);
			}
		}
		const sheet = await page.context().newPage();
		await sheet.setViewportSize({ width: 1290, height: 945 });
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
