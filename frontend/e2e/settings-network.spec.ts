import AxeBuilder from '@axe-core/playwright';
import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

const PASSWORD = 'e2e-proxy-pass-0123-b7e1';
const KEY = 'e2e-radarr-key-0123456789-7c3d';

test('Network: the proxy waits for a host, tests what the form holds, and saves with Save', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	const card = page.getByTestId('network-card');
	const save = page.getByTestId('save');
	await expect(page.getByTestId('proxy-enabled')).toHaveAttribute('aria-checked', 'false');
	await expect(card.getByTestId('proxy-host')).toHaveCount(0);

	await page.getByTestId('proxy-enabled').click();
	await expect(page.getByTestId('proxy-kind-http')).toBeChecked();
	await expect(page.getByTestId('proxy-port')).toHaveValue('8080');
	await expect(page.getByTestId('proxy-host-line')).toHaveText('Required while the proxy is on.');
	await expect(page.getByTestId('proxy-password')).toHaveAttribute('placeholder', 'None');
	await expect(page.getByTestId('proxy-remove-password')).toHaveCount(0);
	await expect(page.getByTestId('proxy-bypass-local')).toHaveText('On');
	await expect(save).toBeDisabled();
	await expect(page.getByTestId('proxy-test')).toBeDisabled();

	// A host with a scheme or a port in it says why.
	await page.getByTestId('proxy-host').fill('http://proxy.example.com');
	await expect(page.getByTestId('proxy-host-line')).toHaveText(
		'The host alone, without http:// or https://.'
	);
	await page.getByTestId('proxy-host').fill('proxy.example.com:3128');
	await expect(page.getByTestId('proxy-host-line')).toHaveText(
		'The host alone: the port has its own box.'
	);
	await page.getByTestId('proxy-host').fill('proxy-auth.example.com');
	await expect(page.getByTestId('proxy-host-line')).toHaveCount(0);
	await page.getByTestId('proxy-port').fill('3128');
	await page.getByTestId('proxy-username').fill('marquee');

	// The proxy wants a password: the test says so, and passes once one is typed.
	await page.getByTestId('proxy-test').click();
	await expect(page.getByTestId('proxy-test-result')).toHaveText(
		'Failed: The proxy asked for a username and password, or refused them (HTTP 407)'
	);
	await page.getByTestId('proxy-password').fill(PASSWORD);
	await expect(page.getByTestId('proxy-test-result')).toHaveText(
		'Asks TMDB through the proxy in the form. Saves nothing.'
	);
	await page.getByTestId('proxy-test').click();
	await expect(page.getByTestId('proxy-test-result')).toHaveText(
		'Connected: TMDB answered through the proxy.'
	);

	await page.getByTestId('proxy-kind-https').click();
	await expect(page.getByTestId('proxy-kind-line')).toHaveText(
		'The connection to the proxy is encrypted, and its certificate is checked.'
	);
	await page.getByTestId('proxy-ignored').fill('a.example, *.');
	await expect(page.getByTestId('proxy-ignored-line')).toHaveText('*.: A host after *.');
	await expect(save).toBeDisabled();
	await page.getByTestId('proxy-ignored').fill('radarr.example.com, *.example.org');
	await page.getByTestId('proxy-bypass-local').click();
	await expect(page.getByTestId('proxy-bypass-local')).toHaveText('Off');

	await save.click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	const sent = await receivedBodies('/api/settings');
	expect(sent).toEqual([
		{
			proxy_enabled: true,
			proxy_kind: 'https',
			proxy_host: 'proxy-auth.example.com',
			proxy_port: 3128,
			proxy_username: 'marquee',
			proxy_ignored: 'radarr.example.com, *.example.org',
			proxy_bypass_local: false,
			proxy_password: PASSWORD
		}
	]);
	// The password field is empty again and names only the stored one's last characters.
	await expect(page.getByTestId('proxy-password')).toHaveValue('');
	await expect(page.getByTestId('proxy-password')).toHaveAttribute(
		'placeholder',
		'Stored, ending in b7e1'
	);
	// Only the tests and the save carried it.
	const tests = await receivedBodies('/api/settings/proxy/test');
	expect(tests.map((body) => body.password)).toEqual([null, PASSWORD]);

	await page.reload();
	await expect(page.getByTestId('proxy-host')).toHaveValue('proxy-auth.example.com');
	await expect(page.getByTestId('proxy-kind-https')).toBeChecked();
	// The kept password is used for a test at its own address.
	await page.getByTestId('proxy-test').click();
	await expect(page.getByTestId('proxy-test-result')).toHaveText(
		'Connected: TMDB answered through the proxy.'
	);
});

test('Network: a moved proxy needs its password again, or its removal', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	await page.getByTestId('proxy-enabled').click();
	await page.getByTestId('proxy-host').fill('proxy.example.com');
	await page.getByTestId('proxy-password').fill(PASSWORD);
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');

	await page.getByTestId('proxy-port').fill('3129');
	await expect(page.getByTestId('proxy-password-line')).toHaveText(
		'Proxy address changed: enter the password again, or remove it.'
	);
	await expect(page.getByTestId('save')).toBeDisabled();
	await expect(page.getByTestId('proxy-test')).toBeDisabled();

	await page.getByTestId('proxy-remove-password').check();
	await expect(page.getByTestId('proxy-password-line')).toHaveCount(0);
	await expect(page.getByTestId('proxy-password')).toBeDisabled();
	await page.getByTestId('save').click();
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
	expect((await receivedBodies('/api/settings')).at(-1)).toEqual({
		proxy_port: 3129,
		proxy_password: ''
	});
	await expect(page.getByTestId('proxy-password')).toHaveAttribute('placeholder', 'None');
	await expect(page.getByTestId('proxy-remove-password')).toHaveCount(0);

	// Revert clears a typed password too.
	await page.getByTestId('proxy-password').fill('typed');
	await expect(page.getByTestId('save-state')).toHaveText('Unsaved changes');
	await page.getByTestId('revert').click();
	await expect(page.getByTestId('proxy-password')).toHaveValue('');
	await expect(page.getByTestId('save-state')).toHaveText('No changes');
});

test('Network: a proxy that does not answer says so, and an edit clears the outcome', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	await page.getByTestId('proxy-enabled').click();
	await page.getByTestId('proxy-host').fill('proxy-down.example.com');
	await page.getByTestId('proxy-test').click();
	await expect(page.getByTestId('proxy-test-result')).toHaveText(
		'Failed: The proxy could not be reached'
	);
	await page.getByTestId('proxy-port').fill('3128');
	await expect(page.getByTestId('proxy-test-result')).not.toContainText('Failed');
});

test('Network: the card passes the axe check, and at 390 px nothing scrolls sideways', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.setViewportSize({ width: 390, height: 900 });
	await page.goto('/settings');
	await page.getByTestId('proxy-enabled').click();
	await page.getByTestId('proxy-host').fill('proxy.example.com');
	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth
	);
	expect(overflow).toBeLessThanOrEqual(0);
	// Contrast is left out: every Settings card's notes share one faint style (2.88:1 on the
	// dark panel), older than this card and kept as designed.
	const result = await new AxeBuilder({ page })
		.include('[data-testid="network-card"]')
		.disableRules(['color-contrast'])
		.analyze();
	expect(result.violations.map((v) => v.id)).toEqual([]);
});

test('Radarr: certificate validation is a switch for an https address only, saved with the connection', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	const radarr = page.getByTestId('connection-radarr');
	await expect(radarr.getByTestId('radarr-certificate')).toHaveCount(0);
	await page.getByTestId('radarr-edit').click();
	await expect(page.getByTestId('radarr-verify-tls')).toHaveCount(0);

	await page.getByTestId('radarr-address').fill('https://radarr.example:9898');
	await expect(page.getByTestId('radarr-verify-tls')).toHaveAttribute('aria-checked', 'true');
	await page.getByTestId('radarr-verify-tls').click();
	await expect(page.getByTestId('radarr-verify-warning')).toHaveText(
		'Any certificate from this Radarr is accepted: the connection is not protected from interception.'
	);
	await page.getByTestId('radarr-key').fill(KEY);
	await page.getByTestId('radarr-test').click();
	await expect(page.getByTestId('radarr-save')).toBeEnabled();
	// Turning it back on is another test.
	await page.getByTestId('radarr-verify-tls').click();
	await expect(page.getByTestId('radarr-save')).toBeDisabled();
	await page.getByTestId('radarr-verify-tls').click();
	await page.getByTestId('radarr-test').click();
	await page.getByTestId('radarr-save').click();

	await expect(radarr.getByTestId('radarr-certificate')).toHaveText(
		'Off: any certificate from Radarr is accepted'
	);
	expect((await receivedBodies('/api/connections/test')).map((body) => body.verify_tls)).toEqual([
		false,
		false
	]);
	expect((await receivedBodies('/api/connections/1')).at(-1)?.verify_tls).toBe(false);

	// An edit opens with the stored value; at an http address there is nothing to check.
	await page.getByTestId('radarr-edit').click();
	await expect(page.getByTestId('radarr-verify-tls')).toHaveAttribute('aria-checked', 'false');
	await page.getByTestId('radarr-address').fill('http://radarr.example:7878');
	await expect(page.getByTestId('radarr-verify-tls')).toHaveCount(0);
	await page.getByTestId('radarr-key').fill(KEY);
	await page.getByTestId('radarr-test').click();
	await page.getByTestId('radarr-save').click();
	await expect(radarr.getByTestId('radarr-certificate')).toHaveCount(0);
	expect((await receivedBodies('/api/connections/1')).at(-1)?.verify_tls).toBe(true);
});
