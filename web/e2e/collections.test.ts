import { expect, type Locator, type Page } from '@playwright/test';
import { drawnLines, expectMarkedCurrent } from './support/cues.ts';
import {
	COLLECTIONS,
	collection,
	collectionIdentifier,
	titleOf,
	type Username
} from './support/fixture.mjs';
import {
	ApiSession,
	VIEWPORTS,
	horizontalOverflow,
	logOut,
	signIn,
	test
} from './support/harness.ts';

/*
 * Checks that do not depend on the role sign in as users other tests seldom use: the web keeps
 * at most 10 sessions per user and ends the oldest, so a burst of parallel sign-ins as one user
 * could end the session of a test still running.
 */

const MAG = 'heliophysics.solar-wind.ace.mag-l2-2024';
const DRAFT = 'heliophysics.solar-wind.ace.mag-l1-draft';
const FLARES = 'space-weather.alerts.flare-list-2024';
const STORMS = 'space-weather.alerts.storm-count-2024';
const SWE = 'heliophysics.solar-wind.wind.swe-2023';
const LEAF = 'heliophysics.deep.a.b.c.leaf';

/** The address of a collection's page, by its full identifier: `/catalogs/<catalog>/collections/<rest>`. */
function collectionPath(identifier: string, tab = ''): string {
	const [catalog, ...rest] = identifier.split('.');
	return `/catalogs/${catalog}/collections/${rest.join('.')}${tab}`;
}

/** The value a definition list gives for a term, inside `scope`. */
function definition(scope: Locator, term: string): Locator {
	return scope.locator(`xpath=.//dt[normalize-space()="${term}"]/following-sibling::dd[1]`);
}

function main(page: Page): Locator {
	return page.getByRole('main');
}

function metadata(page: Page): Locator {
	return main(page).getByRole('region', { name: 'Metadata' });
}

function tabs(page: Page): Locator {
	return main(page).getByRole('navigation', { name: 'Collection' });
}

/** A field of the API's own answer for a collection, as some user sees it. */
async function apiCollection(username: Username, identifier: string) {
	const [catalog, ...rest] = identifier.split('.');
	const { status, body } = await (
		await ApiSession.as(username)
	).get(`catalogs/${catalog}/collections/${rest.join('.')}`);
	return { status, body: typeof body === 'object' && body !== null ? body : {} };
}

test.describe('an active collection', () => {
	test('heads its pages with a title, copy control and state', async ({ page }) => {
		await signIn(page, 'bob');
		await page.goto(collectionPath(MAG));
		await expect(page).toHaveTitle(`${titleOf(MAG)} · Heliophysics · Datalake`);
		const header = main(page).locator('header');
		await expect(header.getByRole('heading', { level: 1 })).toHaveText(titleOf(MAG));
		await expect(header.getByRole('button', { name: 'Copy full path' })).toBeVisible();
		await expect(main(page).getByText('Active', { exact: true })).toBeVisible();
		await expect(main(page)).toContainText(String(collection(MAG).metadata.description));
		await expect(tabs(page).getByRole('link')).toHaveText([
			'Overview',
			'Metadata',
			'Activity',
			'Schema',
			'Assets',
			'CLI'
		]);
		await expect(tabs(page).getByRole('link', { name: 'Overview' })).toHaveAttribute(
			'aria-current',
			'page'
		);
		const crumbs = page
			.getByRole('navigation', { name: 'Breadcrumb', includeHidden: true })
			.getByRole('link', { includeHidden: true });
		await expect(crumbs).toHaveText([
			'Heliophysics Division',
			'Heliophysics',
			'solar-wind',
			'ace',
			'mag-l2-2024'
		]);
		await expect(crumbs.last()).toHaveAttribute('aria-current', 'page');
		await expect(crumbs.last()).toHaveAttribute('href', collectionPath(MAG));
	});

	test('shows its full metadata against the catalog schema on Metadata', async ({ page }) => {
		await signIn(page, 'carol');
		await page.goto(collectionPath(MAG, '/metadata'));
		const fields = metadata(page);
		await expect(fields.locator('xpath=./dl/div/dt')).toHaveText([
			'Contacts',
			'End time',
			'Instrument',
			'Keywords',
			'Labels',
			'Start time'
		]);
		const start = definition(fields, 'Start time').locator('time');
		await expect(start).toHaveText('2024-01-01 00:00 UTC');
		await expect(start).toHaveAttribute('datetime', '2024-01-01T00:00:00.000Z');
		await expect(definition(fields, 'End time')).toHaveText('2024-12-31 23:59 UTC');
		const keywords = definition(fields, 'Keywords');
		await expect(keywords.getByRole('listitem')).toHaveText(['magnetic field', 'solar wind', 'L1']);
		await expect(keywords.getByRole('link')).toHaveCount(0);
		const contacts = definition(fields, 'Contacts').getByRole('listitem');
		await expect(contacts).toHaveCount(2);
		await expect(
			contacts.first().getByRole('link', { name: 'ace-mag@example.org' })
		).toHaveAttribute('href', 'mailto:ace-mag@example.org');
		await expect(contacts.last()).toContainText('Science data center');
		await expect(contacts.last().getByRole('link')).toHaveCount(0);
		const labels = definition(fields, 'Labels').getByRole('link');
		await expect(labels).toHaveText(['instrument: mag', 'level: l2', 'mission: ace']);
		await expect(labels.last()).toHaveAttribute(
			'href',
			'/search?catalog=heliophysics&label=mission%3Dace'
		);
		// The name starts with what the chip shows and says that it searches.
		await expect(labels.last()).toHaveAccessibleName(
			'mission: ace, search the catalog for this label'
		);
		await expect(main(page).getByRole('region', { name: /problems? in the metadata/ })).toHaveCount(
			0
		);
	});

	test('shows timestamps, schema, metadata export and record revision', async ({ page }) => {
		const { body } = await apiCollection('erin', MAG);
		await signIn(page, 'bob');
		await page.goto(collectionPath(MAG));
		const record = main(page)
			.locator('details')
			.filter({ has: page.getByText('Record details', { exact: true }) });
		await record.locator('summary').click();
		await expect(definition(record, 'Created')).toContainText('by dave');
		await expect(definition(record, 'Activated').locator('time')).toHaveText(
			/^\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$/
		);
		await expect(definition(record, 'Schema').getByRole('link')).toHaveText('huron-base v1');
		await expect(
			definition(record, 'Metadata file').getByRole('link', { name: 'metadata.json' })
		).toHaveAttribute('href', collectionPath(MAG, '/metadata.json'));

		const version = 'version' in body ? String(body.version) : '';
		await expect(record).toContainText(`Record revision ${version}`);
		await expect(record).toContainText('id' in body ? String(body.id) : 'no id');
	});

	test('lists what happened to it, without links back to itself', async ({ page }) => {
		await signIn(page, 'bob');
		await page.goto(collectionPath(MAG, '/activity'));
		const entries = main(page)
			.getByRole('list', { name: 'Collection activity' })
			.getByRole('listitem');
		await expect(entries).toHaveCount(2);
		await expect(entries.nth(0)).toContainText('Activated (revision 2)');
		await expect(entries.nth(1)).toContainText('Created a collection');
		await expect(entries.getByRole('link')).toHaveCount(0);
	});

	test("shows its catalog's schema when it has no override", async ({ page }) => {
		await signIn(page, 'alice');
		await page.goto(collectionPath(MAG, '/schema'));
		await expect(main(page).getByRole('heading', { level: 2, name: /^Schema/ })).toHaveText(
			'Schema huron-base v1'
		);
		await expect(main(page).getByText('Huron base metadata', { exact: true })).toBeVisible();
		await expect(
			main(page)
				.getByRole('table', { name: "Fields of the collection's schema" })
				.getByRole('rowheader')
				.first()
		).toHaveText(/^Title/);
		await expect(main(page).getByRole('heading', { name: 'Schema override' })).toHaveCount(0);
	});

	test('serves its metadata.json as it is, inline and sandboxed', async ({ page }) => {
		await signIn(page, 'carol');
		const response = await page.request.get(collectionPath(MAG, '/metadata.json'));
		expect(response.status()).toBe(200);
		expect(response.headers()).toMatchObject({
			'content-type': 'application/json',
			'content-disposition': 'inline',
			'content-security-policy': "default-src 'none'; sandbox",
			'cache-control': 'private, no-store',
			'x-content-type-options': 'nosniff'
		});
		const sidecar: unknown = await response.json();
		expect(sidecar).toMatchObject({
			huron: 1,
			identifier: MAG,
			organization: 'helio',
			catalog: 'heliophysics',
			schema: { name: 'huron-base', version: 1 },
			metadata: collection(MAG).metadata,
			created_by: 'dave'
		});
		expect((await response.text()).endsWith('\n')).toBe(true);
	});
});

test.describe('a draft', () => {
	test('answers its metadata.json with a page of its own that fits a phone', async ({ page }) => {
		// An endpoint's error is the static page, `src/error.html`, without the shell.
		await page.setViewportSize(VIEWPORTS.phone);
		await signIn(page, 'bob');
		const response = await page.goto(collectionPath(DRAFT, '/metadata.json'));
		expect(response?.status()).toBe(404);
		await expect(
			page.getByRole('heading', { name: 'Page unavailable (404)', level: 1 })
		).toBeVisible();
		expect(await horizontalOverflow(page)).toBe(0);
		const card = await page.getByRole('main').boundingBox();
		expect(card !== null && card.x >= 0 && card.x + card.width <= VIEWPORTS.phone.width).toBe(true);
	});

	test('is not found for a reader, inside its catalog', async ({ page }) => {
		expect((await apiCollection('erin', DRAFT)).status).toBe(404);
		await signIn(page, 'erin');
		const response = await page.goto(collectionPath(DRAFT));
		expect(response?.status()).toBe(404);
		await expect(main(page).getByRole('heading', { level: 1 })).toHaveText(
			"Not found, or you don't have access."
		);
		await expect(
			main(page).getByRole('link', { name: 'Back to Heliophysics Division' })
		).toHaveAttribute('href', '/orgs/helio');
		const crumbs = page
			.getByRole('navigation', { name: 'Breadcrumb', includeHidden: true })
			.getByRole('link', { includeHidden: true });
		await expect(crumbs).toHaveText(['Heliophysics Division', 'Heliophysics']);
		const tree = page.getByRole('navigation', { name: 'Explorer' });
		await expect(tree.getByRole('link', { name: 'mag-l1-draft' })).toHaveCount(0);
		expect((await page.request.get(collectionPath(DRAFT, '/metadata.json'))).status()).toBe(404);
	});

	for (const username of ['dave', 'carol'] satisfies Username[]) {
		test(`shows ${username} what it lacks and how to activate it`, async ({ page }) => {
			await signIn(page, username);
			await page.goto(collectionPath(DRAFT));
			const header = main(page).locator('header');
			await expect(header.getByRole('heading', { level: 1 })).toHaveText(titleOf(DRAFT));
			await expect(main(page).getByText('Draft', { exact: true })).toBeVisible();
			await expect(main(page)).toContainText(
				'Only contributors and administrators can see this draft until activation.'
			);
			await expect(tabs(page).getByRole('link', { name: 'Files' })).toHaveCount(0);
			const problems = main(page).getByRole('region', { name: '1 problem in the metadata' });
			await expect(problems).toContainText("'description' is a required property");
			await tabs(page).getByRole('link', { name: 'CLI', exact: true }).click();
			const activate = main(page).getByRole('region', { name: 'Activate this draft' });
			await expect(activate.locator('pre')).toHaveText(
				`datalake --catalog heliophysics activate collection ${DRAFT}`
			);
			await expect(
				main(page).getByRole('region', { name: 'Assign a registry schema' }).locator('pre')
			).toHaveText(`datalake --catalog heliophysics set schema <schema-id> ${DRAFT}`);
			await tabs(page).getByRole('link', { name: 'Metadata', exact: true }).click();
			await expect(definition(metadata(page), 'Description')).toHaveText('Missing');
		});
	}
});

test.describe('an incomplete collection', () => {
	test('names what the schema now requires and marks it missing', async ({ page }) => {
		await signIn(page, 'erin');
		await page.goto(collectionPath(FLARES));
		await expect(main(page).getByText('Incomplete', { exact: true })).toBeVisible();
		await expect(main(page)).toContainText(
			"The catalog's schema now requires fields this collection lacks."
		);
		const problems = main(page).getByRole('region', { name: '1 problem in the metadata' });
		await expect(problems.getByRole('listitem')).toHaveText(["'mission' is a required property"]);
		await expect(main(page).getByRole('region', { name: /^Complete the metadata/ })).toHaveCount(0);
		await tabs(page).getByRole('link', { name: 'Metadata', exact: true }).click();
		await expect(definition(metadata(page), 'Mission')).toHaveText('Missing');
		await expect(metadata(page).getByRole('link', { name: 'metadata.json' })).toBeVisible();
	});

	test('shows contributors how to edit and publish its metadata', async ({ page }) => {
		await signIn(page, 'dave');
		await page.goto(collectionPath(FLARES, '/cli'));
		const hint = main(page).getByRole('region', { name: 'Complete the metadata, then publish it' });
		await expect(hint.locator('pre')).toHaveText(
			`datalake --catalog space-weather edit meta ${FLARES}\n` +
				`datalake --catalog space-weather publish meta ${FLARES}`
		);
		await expect(
			main(page).getByRole('region', { name: 'Assign a registry schema' })
		).toBeVisible();
	});
});

test.describe('a collection whose schema override no longer fits', () => {
	// The space-weather schema, assigned after its activation, types mission as text.
	test('says so, shows its fields by their keys, and gives a reader its checkout', async ({
		page
	}) => {
		await signIn(page, 'erin');
		await page.goto(collectionPath(STORMS));
		await expect(main(page).getByText('Incomplete', { exact: true })).toBeVisible();
		await expect(main(page)).toContainText(
			'The collection and catalog schemas have conflicting requirements.'
		);
		await expect(main(page)).not.toContainText("The catalog's schema now requires fields");
		const problems = main(page).getByRole('region', {
			name: '1 problem with the collection schema'
		});
		await expect(problems).toContainText(
			'A contributor can change the pin or the inline override there.'
		);
		await expect(problems.getByRole('listitem')).toHaveCount(1);

		await tabs(page).getByRole('link', { name: 'CLI', exact: true }).click();
		await expect(
			main(page).getByRole('region', { name: 'With the CLI' }).getByRole('region')
		).toHaveCount(1);
		await expect(
			main(page).getByRole('region', { name: 'Select this collection' }).locator('pre')
		).toHaveText(`datalake --catalog space-weather checkout ${STORMS}`);
		await tabs(page).getByRole('link', { name: 'Metadata', exact: true }).click();
		await expect(metadata(page)).toContainText(
			'The collection and catalog schemas conflict. The fields show by their keys.'
		);
		await expect(definition(metadata(page), 'Mission')).toHaveText('7');
	});

	test('shows a contributor how to replace or remove the override, not to edit the metadata', async ({
		page
	}) => {
		await signIn(page, 'dave');
		await page.goto(collectionPath(STORMS, '/cli'));
		await expect(
			main(page)
				.getByRole('region', {
					name: 'Replace the schema override with one that fits the catalog schema'
				})
				.locator('pre')
		).toHaveText(`datalake --catalog space-weather set override <override.json> ${STORMS}`);
		await expect(
			main(page).getByRole('region', { name: 'Remove the schema override' }).locator('pre')
		).toHaveText(`datalake --catalog space-weather unset override ${STORMS}`);
		await expect(
			main(page).getByRole('region', { name: 'Complete the metadata, then publish it' })
		).toHaveCount(0);
		await expect(
			main(page).getByRole('region', { name: 'Assign a registry schema' })
		).toBeVisible();
	});

	test('shows its override alone on the Schema tab, and why there is no composed schema', async ({
		page
	}) => {
		await signIn(page, 'carol');
		await page.goto(collectionPath(STORMS, '/schema'));
		await expect(
			main(page).getByText(
				"The assigned schemas cannot be combined. Change the collection's assignment or its inline override."
			)
		).toBeVisible();
		await expect(
			main(page).getByRole('table', { name: "Fields of the collection's schema" })
		).toHaveCount(0);
		const override = main(page).getByRole('region', { name: 'Schema override', exact: true });
		await expect(
			override.getByRole('table', { name: 'Fields of the schema override' }).getByRole('rowheader')
		).toHaveText([/^Network number/]);
		await expect(override.getByText('Storm count additions', { exact: true })).toBeVisible();
	});
});

test.describe('a collection beyond the first page', () => {
	test('is pinned in the explorer where it lies beyond the first page of its namespace', async ({
		page
	}) => {
		const later = COLLECTIONS.filter(({ namespace }) => namespace === 'fields')[54];
		await signIn(page, 'bob');
		await page.goto(collectionPath(collectionIdentifier(later)));
		const tree = page.getByRole('navigation', { name: 'Explorer' });
		const fields = tree
			.getByRole('listitem')
			.filter({ has: page.getByRole('button', { name: 'Contents of fields' }) })
			.last();
		const links = fields.getByRole('list').first().getByRole('link');
		// The first page of 50, More…, then the current collection.
		await expect(links).toHaveCount(52);
		await expect(links.nth(50)).toHaveText('More…');
		await expect(links.nth(51)).toHaveText(later.name);
		await expect(links.nth(51)).toHaveAttribute('aria-current', 'page');
		await expectMarkedCurrent(links.nth(51), links.nth(0));
	});
});

test.describe('a deep collection', () => {
	test('shows the way down to it in the breadcrumbs and the explorer', async ({ page }) => {
		await signIn(page, 'alice');
		await page.goto(collectionPath(LEAF));
		await expect(
			page
				.getByRole('navigation', { name: 'Breadcrumb', includeHidden: true })
				.getByRole('link', { includeHidden: true })
		).toHaveText(['Heliophysics Division', 'Heliophysics', 'deep', 'a', 'b', 'c', 'leaf']);
		const tree = page.getByRole('navigation', { name: 'Explorer' });
		for (const name of ['deep', 'a', 'b', 'c']) {
			await expect(tree.getByRole('button', { name: `Contents of ${name}` })).toHaveAttribute(
				'aria-expanded',
				'true'
			);
		}
		await expect(tree.getByRole('link', { name: 'leaf' })).toHaveAttribute('aria-current', 'page');
		await expect(main(page).getByRole('region', { name: 'At a glance' })).toContainText(
			"Explore the Metadata tab for this collection's recorded details."
		);
	});

	test("marks its section, not the page, on the collection's other tabs", async ({ page }) => {
		await signIn(page, 'carol');
		await page.goto(collectionPath(LEAF, '/schema'));
		await expect(
			page.getByRole('navigation', { name: 'Explorer' }).getByRole('link', { name: 'leaf' })
		).toHaveAttribute('aria-current', 'true');
		await expect(
			page
				.getByRole('navigation', { name: 'Breadcrumb', includeHidden: true })
				.getByRole('link', { name: 'leaf', includeHidden: true })
		).not.toHaveAttribute('aria-current');
	});
});

test.describe('a collection with every kind of value', () => {
	test('keeps Overview focused and opens the full record through Metadata', async ({ page }) => {
		await signIn(page, 'carol');
		await page.goto(collectionPath(SWE));
		const summary = main(page).getByRole('region', { name: 'At a glance' });
		await expect(summary.locator('dl > div > dt')).toHaveText([
			'Instrument',
			'Start time',
			'End time',
			'Keywords',
			'Labels'
		]);
		await expect(main(page).getByRole('heading', { name: 'Other fields' })).toHaveCount(0);
		await expect(
			main(page).getByText('Record details', { exact: true }).locator('..')
		).not.toHaveAttribute('open');
		await expect(main(page).getByRole('region', { name: 'With the CLI' })).toHaveCount(0);
		await expect(tabs(page).getByRole('link', { name: 'CLI', exact: true })).toBeVisible();
		await summary.getByRole('link', { name: 'View all metadata' }).click();
		await expect(page).toHaveURL(collectionPath(SWE, '/metadata'));
		await expect(tabs(page).getByRole('link', { name: 'Metadata', exact: true })).toHaveAttribute(
			'aria-current',
			'page'
		);
		await expect(definition(metadata(page), 'Processing')).toContainText('L2');
		await expect(metadata(page).getByRole('heading', { name: 'Other fields' })).toBeVisible();
	});

	test('shows each value as its schema override describes it', async ({ page }) => {
		await signIn(page, 'bob');
		await page.goto(collectionPath(SWE, '/metadata'));
		const fields = metadata(page);
		await expect(definition(fields, 'Release date').locator('time')).toHaveAttribute(
			'datetime',
			'2024-03-15'
		);
		const landing = definition(fields, 'Landing page').getByRole('link');
		await expect(landing).toHaveAttribute('href', 'https://data.example.org/wind/swe/2023/');
		await expect(landing).toHaveAttribute('rel', 'noopener noreferrer');
		await expect(definition(fields, 'Mirror')).toHaveText(
			'ftp://ftp.example.org/pub/wind/swe/2023/'
		);
		await expect(definition(fields, 'Mirror').getByRole('link')).toHaveCount(0);
		await expect(definition(fields, 'Cadence (s)')).toHaveText('92');
		await expect(definition(fields, 'Fill value')).toHaveText('-9999.5');
		await expect(definition(fields, 'Calibrated')).toHaveText('Yes');
		await expect(definition(fields, 'Energy bands (eV)').getByRole('listitem')).toHaveText([
			'150',
			'300',
			'600',
			'1200'
		]);
		const processing = definition(fields, 'Processing');
		await expect(definition(processing, 'Level')).toHaveText('L2');
		await expect(definition(processing, 'Reprocessed')).toHaveText('No');
		await expect(fields.getByRole('heading', { name: 'Other fields', level: 3 })).toBeVisible();
		await expect(definition(fields, 'Archive note')).toContainText('See the release notes.');
	});

	test('shows numbers exactly, however small or large', async ({ page }) => {
		await signIn(page, 'bob');
		await page.goto(collectionPath(SWE, '/metadata'));
		const calibration = definition(metadata(page), 'Calibration');
		await expect(definition(calibration, 'Proton mass kg')).toHaveText('1.67262192e-27');
		await expect(definition(calibration, 'Cdf fill value')).toHaveText('-1e+31');
	});

	test('shows its schema override apart from the schema it composes', async ({ page }) => {
		await signIn(page, 'alice');
		await page.goto(collectionPath(SWE, '/schema'));
		await expect(main(page).getByRole('heading', { level: 2, name: /^Schema huron/ })).toHaveText(
			"Schema huron-base v1 with this collection's override"
		);
		const schema = main(page).getByRole('region', { name: /^Schema huron-base v1 with/ });
		const composed = schema.getByRole('table', { name: "Fields of the collection's schema" });
		await expect(composed.getByRole('rowheader').filter({ hasText: /^Release date/ })).toHaveCount(
			1
		);
		// The API gives the composed document the override's title and huron-base's description:
		// neither introduces the composed table.
		for (const words of ['Wind SWE additions', 'Fields every collection carries.']) {
			await expect(schema.getByText(words, { exact: true })).toHaveCount(0);
		}
		const override = main(page).getByRole('region', { name: 'Schema override', exact: true });
		await expect(
			override
				.getByRole('table', { name: 'Fields of the schema override' })
				.getByRole('rowheader')
				.first()
		).toHaveText(/^Release date/);
		await expect(override.getByText('Wind SWE additions', { exact: true })).toBeVisible();
	});
});

test.describe('activity links', () => {
	test('lead from the catalog log to a collection by its identifier or by its id', async ({
		page
	}) => {
		const { body } = await apiCollection('erin', LEAF);
		const leafId = 'id' in body ? String(body.id) : '';
		await signIn(page, 'bob');
		await page.goto('/catalogs/heliophysics/activity');
		const entries = main(page)
			.getByRole('list', { name: 'Catalog activity' })
			.getByRole('listitem');
		await entries.nth(1).getByRole('link', { name: LEAF }).click();
		await expect(page).toHaveURL(collectionPath(LEAF));
		await expect(main(page).getByRole('heading', { level: 1 })).toHaveText(titleOf(LEAF));

		await page.goBack();
		await entries
			.nth(0)
			.getByRole('link', { name: `collection ${leafId.replaceAll('-', '').slice(-12)}` })
			.click();
		await expect(page).toHaveURL(collectionPath(LEAF));
		await expect(main(page).getByRole('heading', { level: 1 })).toHaveText(titleOf(LEAF));
	});

	test('by id answer 303 to the address by identifier, or say the collection may be gone', async ({
		page
	}) => {
		const { body } = await apiCollection('erin', LEAF);
		const leafId = 'id' in body ? String(body.id) : '';
		await signIn(page, 'carol');
		const moved = await page.request.get(`/collections/${leafId}`, { maxRedirects: 0 });
		expect(moved.status()).toBe(303);
		expect(moved.headers().location).toBe(collectionPath(LEAF));

		const response = await page.goto('/collections/0192f2a4-0000-7000-8000-00000000dead');
		expect(response?.status()).toBe(404);
		await expect(main(page).getByRole('heading', { level: 1 })).toHaveText(
			'Not found, deleted, or you do not have access.'
		);
		await expect(
			main(page).getByRole('link', { name: 'Back to Heliophysics Division' })
		).toBeVisible();
	});

	test('by id say a draft a reader may not see may be gone', async ({ page }) => {
		const { body } = await apiCollection('dave', DRAFT);
		const draftId = 'id' in body ? String(body.id) : '';
		await signIn(page, 'erin');
		const response = await page.goto(`/collections/${draftId}`);
		expect(response?.status()).toBe(404);
		await expect(main(page).getByRole('heading', { level: 1 })).toHaveText(
			'Not found, deleted, or you do not have access.'
		);
	});
});
