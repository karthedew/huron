// Run from the repository root with a local Archify 3.3.5 report directory:
// node web/docs-site/scripts/export-atlas.mjs .archify/<run>
// Publish only the map pixels. An Archify analysis report also contains source excerpts.
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const directory = process.argv[2];
if (!directory) throw new Error('Supply the directory containing python.html and web.html.');
const diagrams = fileURLToPath(new URL('../public/diagrams/', import.meta.url));
const size = 640;
const scale = 2;
const browser = await chromium.launch();
try {
	for (const name of ['python', 'web']) {
		const page = await browser.newPage({
			viewport: { width: 1600, height: 1000 },
			deviceScaleFactor: scale,
			colorScheme: 'dark',
			reducedMotion: 'reduce',
			offline: true
		});
		await page.setContent(await readFile(join(directory, name + '.html'), 'utf8'));
		const canvas = page.locator('#bauify-atlas .atlas-stage canvas');
		// Archify recomputes the circle and label positions when the stage changes size.
		await page.addStyleTag({
			content: `
				#bauify-atlas .atlas-stage {
					max-width: ${size}px;
					height: ${size}px;
					background: var(--bg);
				}
				#bauify-atlas .atlas-stage > :not(canvas) { display: none; }
			`
		});
		await page.waitForFunction((pixels) => {
			const map = document.querySelector('#bauify-atlas .atlas-stage canvas');
			return map?.width === pixels && map.height === pixels;
		}, size * scale);
		const path = join(diagrams, `atlas-${name}.png`);
		await canvas.screenshot({ path });
		console.log(path, await canvas.getAttribute('aria-label'));
		await page.close();
	}
} finally {
	await browser.close();
}
