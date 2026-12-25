import { expect, test } from './fixtures';
import { receivedBodies, resetBackend, signIn } from './helpers';

// The fake's run 13 holds one poster from each source: TMDB (1301, the pick), Mediux
// (1302, made by "sexten"), and fanart.tv (1303).

test.beforeEach(async ({ page }) => {
	await resetBackend();
	await signIn(page);
});

test('The preview says where a poster came from, and no card repeats it', async ({ page }) => {
	await page.goto('/review/13');
	const cards = page.getByTestId('review-card');
	await expect(cards).toHaveCount(3);
	await expect(page.getByTestId('preview-source')).toHaveText('Source: TMDB');
	await expect(cards.getByTestId('poster-source')).toHaveCount(0);
	await expect(cards.getByText(/Source:|Creator:/)).toHaveCount(0);

	await page
		.locator('[data-testid="review-card"][data-candidate="1302"]')
		.getByTestId('open-design')
		.click();
	await expect(page.getByTestId('preview-source')).toHaveText('Source: Mediux · Creator: sexten');
	await page
		.locator('[data-testid="review-card"][data-candidate="1303"]')
		.getByTestId('open-design')
		.click();
	await expect(page.getByTestId('preview-source')).toHaveText('Source: fanart.tv');
});

test('The source filter dims the designs from other sources and keeps the order', async ({
	page
}) => {
	await page.goto('/review/13');
	const filter = page.getByTestId('source-filter');
	await expect(filter.getByTestId('source-all')).toHaveAttribute('aria-pressed', 'true');
	await expect(filter.getByTestId('source-mediux')).toContainText('Mediux');
	await filter.getByTestId('source-mediux').click();
	await expect(filter.getByTestId('source-mediux')).toHaveAttribute('aria-pressed', 'true');
	const dimmed = page.locator('[data-testid="review-card"][data-dimmed]');
	await expect(dimmed).toHaveCount(2);
	await expect(
		page.locator('[data-testid="review-card"][data-candidate="1302"][data-dimmed]')
	).toHaveCount(0);
	// The order is unchanged: the pick is still first.
	await expect(page.getByTestId('review-card').first()).toHaveAttribute('data-candidate', '1301');
	await filter.getByTestId('source-mediux').click();
	await expect(dimmed).toHaveCount(0);
});

test('A run with one source shows no filter', async ({ page }) => {
	await page.goto('/review/12');
	await expect(page.getByTestId('review-card').first()).toBeVisible();
	await expect(page.getByTestId('source-filter')).toHaveCount(0);
});

test('Connections: fanart.tv takes two keys, and Mediux is a switch and a check', async ({
	page
}) => {
	await page.goto('/settings?tab=connections');
	const fanart = page.getByTestId('connection-fanart');
	await expect(fanart.getByTestId('fanart-status')).toHaveText('Not set');
	// Runs cannot ask it before it has a key: there is nothing to switch yet.
	await expect(fanart.getByTestId('fanart-unused')).toHaveText('—');
	await expect(fanart.getByTestId('fanart-switch')).toHaveCount(0);
	await fanart.getByTestId('fanart-key').fill('project-key-0a1b');
	await fanart.getByTestId('fanart-personal-key').fill('personal-key-7c8d');
	await fanart.getByTestId('fanart-test').click();
	await fanart.getByTestId('fanart-save').click();
	await expect(fanart.getByTestId('fanart-personal')).toHaveText('Stored, ends in 7c8d');
	const sent = (await receivedBodies('/api/connections')).at(-1) as Record<string, unknown>;
	expect(sent).toMatchObject({
		kind: 'fanart',
		api_key: 'project-key-0a1b',
		personal_key: 'personal-key-7c8d'
	});
	await expect(fanart.getByTestId('fanart-unused')).toHaveCount(0);
	await expect(fanart.getByRole('switch', { name: 'fanart.tv Used in runs' })).toHaveAttribute(
		'aria-checked',
		'true'
	);
	// The switch stays while the form is open again.
	await fanart.getByTestId('fanart-edit').click();
	await expect(fanart.getByTestId('fanart-switch')).toBeVisible();
	await fanart.getByTestId('fanart-cancel').click();
	await fanart.getByTestId('fanart-switch').click();
	await expect(fanart.getByTestId('fanart-switch')).toHaveAttribute('aria-checked', 'false');
	expect((await receivedBodies('/api/settings')).at(-1)).toEqual({
		provider_fanart_enabled: false
	});

	const mediux = page.getByTestId('connection-mediux');
	await expect(mediux.getByTestId('mediux-status')).toHaveText('Not checked');
	await mediux.getByTestId('mediux-check').click();
	await expect(mediux.getByTestId('mediux-status')).toHaveText('Connected');
	await mediux.getByTestId('mediux-switch').click();
	await expect(mediux.getByTestId('mediux-switch')).toHaveAttribute('aria-checked', 'false');
	expect((await receivedBodies('/api/settings')).at(-1)).toEqual({
		provider_mediux_enabled: false
	});
});

test('Credits name both poster sources', async ({ page }) => {
	await page.goto('/settings?tab=system');
	await expect(page.getByTestId('credits-sources')).toContainText('fanart.tv');
	await expect(page.getByTestId('credits-sources')).toContainText('Mediux');
});

test('A poster restored after a folder wipe keeps its source and creator on the movie page', async ({
	page
}) => {
	await resetBackend({ recoveredMediux: true });
	await page.goto('/movies/2');
	await expect(page.getByTestId('poster-origin')).toHaveText(
		'Origin: Marquee · Chosen by: Deploy policy'
	);
	await expect(page.getByTestId('poster-source')).toHaveText('Source: Mediux · Creator: sexten');
	await expect(page.getByTestId('poster-history')).toContainText(
		'Restored: Missing poster · Chosen by: Deploy policy'
	);
});
