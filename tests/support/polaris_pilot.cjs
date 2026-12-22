// A separate process signs in for each CLI and web session. Never log redirects or credentials.
const { chromium } = require('../../web/node_modules/playwright');
const { readFileSync } = require('node:fs');
const assert = require('node:assert/strict');

async function trial() {
  const { user, password, origin, issuer } = JSON.parse(readFileSync(0, 'utf8'));
  const cli = process.argv[2];
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(15000);
    await page.goto(cli || origin);
    if (!cli) await page.getByRole('link', { name: 'Sign in with your company account' }).click();
    const provider = new URL(issuer).origin;
    await page.waitForURL((url) => url.origin === provider);
    await page.getByLabel('Username or email').fill(user);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: /^Sign in$/i }).click();
    await page.waitForURL((url) => url.origin !== provider && !url.pathname.startsWith('/auth/'));
    if (cli) return;

    const allowed = user !== 'neutral';
    assert.equal((await page.locator('body').innerText()).includes('Constellation Insights'), allowed);
    const inspected = [];
    page.on('response', (response) => {
      const url = new URL(response.url());
      if (url.origin !== origin || !url.pathname.startsWith('/catalogs/sky')) return;
      inspected.push(response.text().then((text) =>
        !/private-sibling|ice(chunk|berg)-hidden|file:\/\/\/home\/polaris|s3\.session-token/.test(text)
      ));
    });
    for (const kind of ['namespace', 'icechunk', 'iceberg']) {
      const scope = kind === 'namespace' ? '' : '/namespaces/wind';
      const name = kind === 'namespace' ? 'science' : kind + '-data';
      const path = origin + '/catalogs/sky' + scope + '/assets?view=' + kind;
      const response = await page.goto(path);
      assert.equal(response.status(), allowed ? 200 : 404);
      if (!allowed) {
        assert.ok(!(await response.text()).includes(name));
        continue;
      }
      await page.getByRole('link', { name, exact: true }).click();
      await page.getByRole('heading', { name, exact: true }).waitFor();
    }
    assert.ok(inspected.length >= 3 && (await Promise.all(inspected)).every(Boolean));
    const logout = await page.request.post(origin + '/logout', {
      headers: { Origin: origin }, maxRedirects: 0
    });
    assert.ok([302, 303].includes(logout.status()));
    assert.ok(!(await page.context().cookies(origin)).some((cookie) => cookie.name === 'huron_session'));
  } finally {
    await browser.close();
  }
}

trial().catch((error) => {
  console.error('Chromium pilot failed', error.name, error.stack?.match(/polaris_pilot.cjs:\d+/)?.[0]);
  process.exitCode = 1;
});
