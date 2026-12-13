// A private copy of the e2e issuer, with one account per simulated user.
import { startFakeIdp } from '../../web/e2e/support/fake-idp.mjs';
import { USERS, USERNAMES } from '../../web/e2e/support/fixture.mjs';

const [port, apiUrl, webOrigin] = process.argv.slice(2);
import { readFileSync } from 'node:fs';
const accounts = JSON.parse(readFileSync(process.env.PERF_ACCOUNTS, 'utf8'));
USERNAMES.length = 0;
for (const [username, role] of Object.entries(accounts)) {
	USERNAMES.push(username);
	USERS[username] = {
		username, name: username, email: username + '@example.org',
		groups: ['perf-' + role], about: role
	};
}
await startFakeIdp({ idpPort: Number(port), proxyPort: 0, apiUrl, webOrigins: [webOrigin] });
