import { spawn, type ChildProcess } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { createServer, request as forward } from 'node:http';
import { expect } from '@playwright/test';
import {
	COOKIES,
	chooseUser,
	loginPath,
	openSettingsDialog,
	SIGN_IN_LINK,
	stack,
	test,
	webCookie
} from './support/harness.ts';
import { huronToken } from './support/seed.mjs';
import { LOOPBACK, webEnvironment } from './support/stack.mjs';

const primary = process.env.HURON_TEST_WEB_VALKEY_URL;

test('sign-in, edits and logout survive rolling web restarts', async ({
	page,
	request,
	context
}) => {
	test.skip(!primary, 'Requires a disposable Valkey primary and a production web build.');
	test.setTimeout(90_000);
	const origin = stack.webOrigins[1];
	const settings = {
		...webEnvironment(stack),
		ORIGIN: origin,
		PORT: '0',
		SHUTDOWN_TIMEOUT: '2',
		HURON_WEB_SESSION_PROVIDER: 'valkey',
		HURON_WEB_SESSION_URL: primary,
		HURON_WEB_SESSION_KEY: randomBytes(32).toString('hex'),
		HURON_WEB_METRICS_TOKEN: randomBytes(32).toString('hex')
	};
	const children = new Set<ChildProcess>();
	async function start() {
		const child = spawn(process.execPath, ['build/index.js'], {
			env: settings,
			stdio: ['ignore', 'pipe', 'inherit']
		});
		children.add(child);
		const [banner] = await once(child.stdout, 'data', { signal: AbortSignal.timeout(15000) });
		const origin = String(banner).match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
		if (!origin) throw Error('The replica did not start on loopback.');
		expect((await request.get(origin + '/readyz')).status()).toBe(200);
		return { origin, child };
	}
	async function stop(child: ChildProcess) {
		if (child.exitCode === null && child.signalCode === null) {
			const exited = once(child, 'exit');
			child.kill('SIGTERM');
			await exited;
		}
		children.delete(child);
	}
	const token = await huronToken(stack, 'alice');
	const headers = { authorization: 'Bearer ' + token };
	const name = 'rolling';
	for (const path of ['organizations', 'organizations/' + name + '/catalogs']) {
		const answer = await request.post(stack.apiUrl + '/api/v1/' + path, {
			headers,
			data: { name, display_name: 'Solar observations' }
		});
		expect(answer.ok()).toBe(true);
	}
	const proxy = createServer();
	try {
		let a = await start(),
			b = await start();
		let current = a;
		// Keep one public origin and route the callback to a different web process.
		proxy.on('request', (incoming, response) => {
			const replica = incoming.url?.startsWith('/auth/callback?') ? b : current;
			const upstream = forward(
				replica.origin,
				{
					path: incoming.url,
					method: incoming.method,
					headers: incoming.headers
				},
				(result) => {
					response.writeHead(result.statusCode ?? 502, result.headers);
					result.pipe(response);
				}
			);
			upstream.on('error', () => response.destroy());
			incoming.pipe(upstream);
		});
		proxy.listen(Number(new URL(origin).port), LOOPBACK);
		await once(proxy, 'listening');
		await page.goto(origin + loginPath('/catalogs/' + name));
		await page.getByRole('link', { name: SIGN_IN_LINK }).click();
		await chooseUser(page, 'alice');
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar observations');
		const cookie = await webCookie(context, COOKIES.session);
		if (!cookie) throw Error('The browser did not receive its session cookie.');
		expect(cookie.httpOnly).toBe(true);
		const dialog = await openSettingsDialog(page, 'Edit catalog');
		await dialog.getByLabel('Display name').fill('Solar wind');
		current = b;
		await stop(a.child);
		await dialog.getByRole('button', { name: 'Save changes' }).click();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar wind');
		a = await start();
		current = a;
		await stop(b.child);
		await page.reload();
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar wind');
		b = await start();
		await page.goto(
			origin + '/auth/login?reauth=1&returnTo=' + encodeURIComponent('/catalogs/' + name)
		);
		await chooseUser(page, 'alice');
		await expect(page.getByRole('heading', { level: 1 })).toHaveText('Solar wind');
		const replacement = await webCookie(context, COOKIES.session);
		if (!replacement) throw Error('The browser did not receive a replacement session cookie.');
		expect(replacement.value).not.toBe(cookie.value);
		const retired = await request.get(a.origin + '/account', {
			headers: { cookie: COOKIES.session + '=' + cookie.value },
			maxRedirects: 0
		});
		expect(retired.status()).toBe(303);
		const auth = { cookie: COOKIES.session + '=' + replacement.value, origin };
		const metrics = async () => {
			const response = await request.get(a.origin + '/metrics', {
				headers: { authorization: 'Bearer ' + settings.HURON_WEB_METRICS_TOKEN }
			});
			return response.text();
		};
		expect(await metrics()).toContain('huron_web_sessions{provider="valkey"} 1');
		const logout = await request.post(b.origin + '/logout', { headers: auth, maxRedirects: 0 });
		expect(logout.status()).toBe(303);
		const revoked = await request.get(a.origin + '/account', { headers: auth, maxRedirects: 0 });
		expect(revoked.status()).toBe(303);
		expect(await metrics()).toContain('huron_web_sessions{provider="valkey"} 0');
	} finally {
		proxy.close();
		proxy.closeAllConnections();
		await Promise.all([...children].map(stop));
	}
});
