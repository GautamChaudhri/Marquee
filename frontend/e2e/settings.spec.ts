import { expect, test } from './fixtures';
import { answeredBodies, connectionOutcome, receivedBodies, resetBackend, signIn } from './helpers';

const KEY = 'e2e-radarr-key-0123456789-7c3d';

test('Settings opens on General; Connections shows Radarr and TMDB at a glance', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings');
	await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toHaveClass(/sr-only/);
	await expect(page.getByRole('tab', { name: 'General' })).toHaveAttribute('aria-selected', 'true');
	await expect(page.getByTestId('settings-general')).toBeVisible();
	await page.getByRole('tab', { name: 'Connections' }).click();
	await expect(page).toHaveURL(/\/settings\?tab=connections$/);
	await expect(page.getByRole('tab', { name: 'Connections' })).toHaveAttribute(
		'aria-selected',
		'true'
	);
	const radarr = page.getByTestId('connection-radarr');
	await expect(page.getByTestId('radarr-status')).toHaveText('Connected');
	await expect(radarr).toContainText('http://radarr.example:7878');
	await expect(radarr).toContainText('7.0.3');
	await expect(page.getByTestId('radarr-movies')).toHaveText(/^\d+ · With a file: \d+$/);
	// Last sync: the date and time only, no job link or state.
	const lastSync = page.getByTestId('radarr-last-sync');
	await expect(lastSync).toHaveText(/\d{4}/);
	await expect(lastSync).not.toContainText('Job');
	await expect(lastSync.getByRole('link')).toHaveCount(0);
	// The key is not shown at rest, not even its last characters; the form tells them.
	await expect(radarr).not.toContainText('API key');
	await expect(radarr).not.toContainText('4f2a');
	// The library folders are the Library folders card's; the Radarr card does not repeat them.
	await expect(radarr).not.toContainText('Folders');
	await expect(radarr).not.toContainText('/data/movies');
	await expect(page.getByTestId('library-folders').getByTestId('folder-row')).toHaveCount(2);
	// Each source is a line of one card, under its own group.
	for (const name of ['Media apps', 'Poster and metadata sources', 'Library setup'])
		await expect(page.getByRole('heading', { level: 2, name, exact: true })).toBeVisible();
	for (const kind of ['tmdb', 'fanart', 'mediux'])
		await expect(page.getByTestId('sources').getByTestId(`connection-${kind}`)).toBeVisible();
	await expect(page.locator('main')).not.toContainText('.env');
	await expect(page.getByTestId('connection-tmdb')).not.toContainText('Read access token');
	await expect(page.getByTestId('connection-tmdb')).not.toContainText('9c1e');
	await expect(page.getByTestId('tmdb-status')).toHaveText('Connected');
	await expect(page.locator('main')).not.toContainText('Later: more Radarr instances, Sonarr.');
	// Opening the tab checked each stored connection again.
	expect(await answeredBodies('/api/connections/1/check')).toHaveLength(1);
	expect(await answeredBodies('/api/connections/2/check')).toHaveLength(1);
	// The tab is in the address; an unknown tab falls back to General.
	await page.getByRole('tab', { name: 'System' }).click();
	await expect(page).toHaveURL(/\/settings\?tab=system$/);
	await expect(page.getByTestId('models')).toBeVisible();
	await page.goto('/settings?tab=sonarr');
	await expect(page.getByTestId('settings-general')).toBeVisible();
});

test('The old System address opens the System tab', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/system');
	await expect(page).toHaveURL(/\/settings\?tab=system$/);
	await expect(page.getByTestId('settings-system')).toBeVisible();
	await expect(
		page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /^Settings/ })
	).toHaveAttribute('aria-current', 'page');
});

test('Save waits for a passed test of the values in the form, and a key goes out only to the server', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	await page.getByTestId('radarr-edit').click();
	const key = page.getByTestId('radarr-key');
	const save = page.getByTestId('radarr-save');
	await expect(key).toHaveValue('');
	await expect(key).toHaveAttribute('type', 'password');
	await expect(key).toHaveAttribute('placeholder', 'Stored, ends in 4f2a');
	await expect(save).toBeDisabled();

	await key.fill(KEY);
	await page.getByTestId('radarr-test').click();
	await expect(page.getByTestId('radarr-result')).toHaveText('Connected · Version: 7.0.3');
	await expect(save).toBeEnabled();

	// Any edit clears the pass.
	await page.getByTestId('radarr-address').fill('http://radarr.example:7879');
	await expect(save).toBeDisabled();
	await expect(page.getByTestId('radarr-result')).toHaveText('Save requires a passed test');
	await page.getByTestId('radarr-test').click();
	await expect(save).toBeEnabled();
	await save.click();

	await expect(page.getByTestId('connection-radarr')).toContainText('http://radarr.example:7879');
	await expect(page.getByTestId('radarr-key')).toHaveCount(0);
	// The edit form tells which key is stored now.
	await page.getByTestId('radarr-edit').click();
	await expect(page.getByTestId('radarr-key')).toHaveAttribute(
		'placeholder',
		'Stored, ends in 7c3d'
	);
	await page.getByTestId('radarr-cancel').click();

	// The key went to the server with the two tests and the save, and came back in no answer.
	const tests = await receivedBodies('/api/connections/test');
	expect(tests.map((body) => body.api_key)).toEqual([KEY, KEY]);
	expect((await receivedBodies('/api/connections/1')).map((body) => body.api_key)).toEqual([KEY]);
	for (const path of [
		'/api/connections',
		'/api/connections/test',
		'/api/connections/1',
		'/api/connections/1/check'
	]) {
		for (const answer of await answeredBodies(path)) expect(answer).not.toContain(KEY);
	}
	// Nor is it anywhere the browser keeps things.
	const kept = await page.evaluate(() =>
		JSON.stringify({
			local: { ...localStorage },
			session: { ...sessionStorage },
			url: location.href
		})
	);
	expect(kept).not.toContain(KEY);
	await expect(page.locator('body')).not.toContainText(KEY);
});

test('A new address needs the key again before anything is sent', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	await page.getByTestId('radarr-edit').click();
	const key = page.getByTestId('radarr-key');
	const why = page.getByTestId('radarr-key-why');
	const testButton = page.getByTestId('radarr-test');

	// Only the path changes: the stored key may be used.
	await page.getByTestId('radarr-address').fill('http://radarr.example:7878/radarr');
	await expect(key).toHaveAttribute('placeholder', 'Stored, ends in 4f2a');
	await expect(why).toHaveCount(0);
	await expect(testButton).toBeEnabled();

	// Another host: the key must be typed again, and Test waits for it.
	await page.getByTestId('radarr-address').fill('http://elsewhere.example:7878');
	await expect(key).toHaveAttribute('placeholder', '');
	await expect(key).toHaveAttribute('required', '');
	await expect(why).toHaveText('Address changed: Enter the API key again.');
	await expect(testButton).toBeDisabled();
	await key.fill(KEY);
	await expect(testButton).toBeEnabled();
	await testButton.click();
	await expect(page.getByTestId('radarr-result')).toHaveText('Connected · Version: 7.0.3');
	const sent = await receivedBodies('/api/connections/test');
	expect(sent.at(-1)).toMatchObject({ address: 'http://elsewhere.example:7878', api_key: KEY });
});

test('A save the server refuses says why and keeps the form', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	await page.getByTestId('radarr-edit').click();
	await page.getByTestId('radarr-key').fill(KEY);
	await page.getByTestId('radarr-test').click();
	await expect(page.getByTestId('radarr-save')).toBeEnabled();
	// Radarr changes its mind between the test and the save; the server tests again.
	await connectionOutcome('key_refused');
	await page.getByTestId('radarr-save').click();
	await expect(page.getByTestId('radarr-result')).toHaveText(
		'Not saved: Radarr refused the API key (HTTP 401)'
	);
	await expect(page.getByTestId('radarr-save')).toBeDisabled();
	await expect(page.getByTestId('radarr-key')).toBeVisible();

	// A failed test leaves Save off.
	await page.getByTestId('radarr-test').click();
	await expect(page.getByTestId('radarr-result')).toHaveText(
		'Radarr refused the API key (HTTP 401)'
	);
	await expect(page.getByTestId('radarr-save')).toBeDisabled();
});

test('With no Radarr the card opens in its form, and a save connects it', async ({ page }) => {
	await resetBackend({ connections: 'not_set' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	await expect(page.getByTestId('radarr-status')).toHaveText('Not set');
	await expect(page.getByTestId('radarr-address')).toBeVisible();
	await expect(page.getByTestId('radarr-key')).toHaveAttribute('placeholder', '');
	await expect(page.getByTestId('radarr-cancel')).toHaveCount(0);
	await page.getByTestId('radarr-address').fill('http://radarr.example:7878');
	await page.getByTestId('radarr-key').fill(KEY);
	await page.getByTestId('radarr-test').click();
	await page.getByTestId('radarr-save').click();
	await expect(page.getByTestId('radarr-status')).toHaveText('Connected');
	await expect(page.getByTestId('radarr-sync')).toBeEnabled();
	await page.getByTestId('radarr-edit').click();
	await expect(page.getByTestId('radarr-key')).toHaveAttribute(
		'placeholder',
		'Stored, ends in 7c3d'
	);
});

test('Leaving with edits not saved asks first', async ({ page }) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/settings?tab=connections');
	await page.getByTestId('radarr-edit').click();
	await page.getByTestId('radarr-key').fill(KEY);

	await page.getByRole('tab', { name: 'System' }).click();
	const dialog = page.getByRole('dialog', { name: 'Discard changes?' });
	await expect(dialog).toBeVisible();
	await dialog.getByRole('button', { name: 'Keep editing' }).click();
	await expect(page).toHaveURL(/\/settings\?tab=connections$/);
	await expect(page.getByTestId('radarr-key')).toHaveValue(KEY);

	await page
		.getByRole('navigation', { name: 'Main' })
		.getByRole('link', { name: /^Library/ })
		.click();
	await expect(dialog).toBeVisible();
	await dialog.getByRole('button', { name: 'Discard' }).click();
	await expect(page).toHaveURL(/\/$/);

	// With nothing changed, nothing is asked.
	await page.goto('/settings?tab=connections');
	await page.getByTestId('radarr-edit').click();
	await page.getByRole('tab', { name: 'System' }).click();
	await expect(page).toHaveURL(/tab=system$/);
	await expect(dialog).toHaveCount(0);
});

test('The menu marks Settings while Radarr fails its check', async ({ page }) => {
	await resetBackend({ connections: 'unreachable' });
	await connectionOutcome('unreachable');
	await signIn(page);
	const nav = page.getByRole('navigation', { name: 'Main' });
	await expect(nav.getByTestId('nav-alert')).toBeVisible();
	await expect(nav.getByTestId('nav-alert')).toHaveAttribute('title', 'Connection issue');
	await page.goto('/settings?tab=connections');
	await expect(page.getByTestId('radarr-status')).toHaveText('Unreachable');
	await expect(page.getByTestId('connection-radarr')).toContainText('No answer at this address');
	await expect(page.getByTestId('radarr-sync')).toBeDisabled();

	// Radarr answers again: a test clears the mark.
	await connectionOutcome('connected');
	await page.getByTestId('radarr-check').click();
	await expect(page.getByTestId('radarr-status')).toHaveText('Connected');
	// The fake's outcome is every service's: TMDB's check on opening failed too.
	await expect(nav.getByTestId('nav-alert')).toBeVisible();
	await page.getByTestId('tmdb-check').click();
	await expect(page.getByTestId('tmdb-status')).toHaveText('Connected');
	await expect(nav.getByTestId('nav-alert')).toHaveCount(0);
});

test('a refused key is named by the label of its field', async ({ page }) => {
	await resetBackend({ connections: 'not_set' });
	await signIn(page);
	await page.goto('/settings?tab=connections');
	// TMDB is stored, and its form opens on Edit; the other two open in theirs.
	await page.getByTestId('tmdb-edit').click();
	await page.getByTestId('radarr-address').fill('http://radarr.test:7878');
	for (const [kind, label] of [
		['radarr', 'API key'],
		['tmdb', 'Read access token'],
		['fanart', 'Project key']
	]) {
		const key = page.getByTestId(`${kind}-key`);
		await expect(key).toHaveAccessibleName(label);
		for (const [typed, problem] of [
			['two words', 'Invalid'],
			['  ', 'Required']
		]) {
			await key.fill(typed);
			await page.getByTestId(`${kind}-test`).click();
			await expect(page.getByTestId(`${kind}-result`)).toHaveText(`${label}: ${problem}`);
		}
	}
	const personal = page.getByTestId('fanart-personal-key');
	await expect(personal).toHaveAccessibleName('Personal key');
	await page.getByTestId('fanart-key').fill('project-key-0a1b');
	await personal.fill('two words');
	await page.getByTestId('fanart-test').click();
	await expect(page.getByTestId('fanart-result')).toHaveText('Personal key: Invalid');
});
