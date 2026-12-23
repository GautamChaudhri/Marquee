import AxeBuilder from '@axe-core/playwright';
import type { Locator, Page } from '@playwright/test';
import { expect, test } from './fixtures';
import { failNext, namesInSight, receivedBodies, resetBackend, signIn } from './helpers';

/** Run 12 is Film 05's, awaiting review, sorted with Title only. */
async function openOnRun(page: Page): Promise<Locator> {
	await signIn(page);
	await page.goto('/review/12');
	await expect(page.getByTestId('preview')).toBeVisible();
	const button = page.getByTestId('movie-text-button');
	await expect(button).toHaveText('Text profile: Title only');
	await button.click();
	const popup = page.getByTestId('movie-text');
	await expect(popup).toBeVisible();
	return popup;
}

/** Count the page's requests to apply the active profile to the movies awaiting review. */
function countApplies(page: Page): () => number {
	let count = 0;
	page.on('request', (request) => {
		if (request.method() === 'POST' && request.url().endsWith('/api/review/text-profile/apply'))
			count += 1;
	});
	return () => count;
}

/** The popup's footer line about run 12, or nothing. */
function runLine(popup: Locator): Locator {
	return popup.getByTestId('run-line');
}

test('Movie text: the button sits directly left of "Rerun" and names the profile', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	const button = page.getByTestId('movie-text-button');
	await expect(button).toHaveText('Text profile: Title only');
	await expect(button.getByTestId('movie-text-tag')).toHaveCount(0);
	const own = await button.boundingBox();
	const rerun = await page.getByTestId('rerun-movie').boundingBox();
	expect(own && rerun).toBeTruthy();
	if (own && rerun) {
		expect(own.x + own.width).toBeLessThanOrEqual(rerun.x);
		expect(rerun.x - (own.x + own.width)).toBeLessThan(24);
		expect(Math.abs(own.y + own.height / 2 - (rerun.y + rerun.height / 2))).toBeLessThan(2);
	}
	// The button says it, so the line under the title does not.
	await expect(page.getByTestId('review-run-meta')).toHaveText(
		/^Run 12 · .+ · Run time: 20 s · Blind$/
	);
});

test('Movie text: the popup follows the active profile until an override is chosen', async ({
	page
}) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await expect(popup.getByRole('heading', { name: 'Text settings: Film 05' })).toBeVisible();
	await expect(popup.getByRole('heading', { name: 'No override' })).toBeVisible();
	const follow = popup.getByTestId('follow-active');
	await expect(follow).toHaveText('Active profile: Title only');
	await expect(follow).toHaveAttribute('aria-pressed', 'true');
	await expect(popup.getByTestId('profile-title')).toHaveText('Title only');
	await expect(popup.getByTestId('profile-note')).toHaveCount(0);
	await expect(popup.getByTestId('rule-title')).toContainText('Required');
	await expect(popup.getByRole('radiogroup')).toHaveCount(0);
	await expect(popup.getByTestId('profile-item-title_only')).toContainText('Active');
	await expect(runLine(popup)).toHaveCount(0);
	await expect(popup.getByTestId('save')).toBeDisabled();
	// "Edit profiles" stands where "New profile" does in the profile popup.
	await expect(popup.getByTestId('edit-profiles')).toHaveText('Edit profiles');
	await expect(popup.getByTestId('new-profile')).toHaveCount(0);

	await popup.getByTestId('profile-item-textless').click();
	await expect(popup.getByTestId('profile-title')).toHaveText('Textless');
	await expect(popup.getByTestId('profile-note')).toHaveText('Override');
	await expect(popup.getByTestId('rule-title')).toContainText('Not allowed');
	await expect(popup.getByTestId('save')).toBeEnabled();
});

test('Movie text: saving an override re-sorts the run in place, and going back undoes it', async ({
	page
}) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();
	expect(await receivedBodies('/api/movies/5/text-settings')).toEqual([
		{ profile_id: 2, extra_allowed: [] }
	]);
	// The movie now overrides with Textless: its tag in the list, the note, a clean form.
	await expect(popup.getByTestId('profile-item-textless')).toContainText('Override');
	await expect(popup.getByTestId('save')).toBeDisabled();
	await expect(runLine(popup)).toHaveCount(0);
	const button = page.getByTestId('movie-text-button');
	await expect(button).toHaveText('Text profile: Textless Override');
	// The page behind reloaded the run: it is sorted with what the button names, so the line
	// under the title no longer names another profile.
	await expect(page.getByTestId('review-run-meta')).not.toContainText('Text profile');

	await popup.getByTestId('follow-active').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toHaveCount(1);
	await expect(button).toHaveText('Text profile: Title only');
	await expect(page.getByTestId('review-run-meta')).not.toContainText('Text profile');
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);
	await expect(button.getByTestId('movie-text-tag')).toHaveCount(0);
});

test('Movie text: additional text is checked as it is added, and removable', async ({ page }) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await expect(popup.getByText('Rule: Optional · Applies under: Any profile')).toBeVisible();
	const field = popup.getByTestId('phrase-input');
	await expect(field).toHaveAttribute('placeholder', 'Text as printed on the poster');
	const add = popup.getByTestId('phrase-add');
	const error = popup.getByTestId('phrase-error');

	await add.click();
	await expect(error).toHaveText('Text: Required');
	await field.fill('   ');
	await expect(error).toHaveCount(0);
	await field.press('Enter');
	await expect(error).toHaveText('Text: Required');

	await field.fill('A Pixar Film');
	await add.click();
	await expect(popup.getByTestId('phrases').getByRole('listitem')).toHaveText(['A Pixar Film']);
	await expect(field).toHaveValue('');

	await field.fill('a pixar film');
	await add.click();
	await expect(error).toHaveText('Text: Already listed');

	await field.fill('x'.repeat(81));
	await add.click();
	await expect(error).toHaveText('Text: 80 characters maximum');

	for (let i = 2; i <= 10; i++) {
		await field.fill(`Phrase ${i}`);
		await field.press('Enter');
	}
	await expect(popup.getByTestId('phrases').getByRole('listitem')).toHaveCount(10);
	await field.fill('One more');
	await add.click();
	await expect(error).toHaveText('Additional allowed text: 10 entries maximum');

	for (let i = 2; i <= 10; i++) {
		await popup.getByRole('button', { name: `Remove Phrase ${i}` }).click();
	}
	await expect(popup.getByTestId('phrases').getByRole('listitem')).toHaveText(['A Pixar Film']);
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();
	expect(await receivedBodies('/api/movies/5/text-settings')).toEqual([
		{ profile_id: null, extra_allowed: ['A Pixar Film'] }
	]);
	await expect(page.getByTestId('movie-text-button')).toHaveText(
		'Text profile: Title only Allowed text: 1'
	);
});

test('Movie text: closing with unsaved changes asks first', async ({ page }) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('cancel').click();
	const ask = page.getByRole('dialog', { name: 'Discard changes' });
	await expect(ask).toBeVisible();
	await ask.getByRole('button', { name: 'Cancel' }).click();
	await expect(popup.getByTestId('profile-note')).toHaveText('Override');
	await page.keyboard.press('Escape');
	await ask.getByRole('button', { name: 'Discard' }).click();
	await expect(popup).toHaveCount(0);
	expect(await receivedBodies('/api/movies/5/text-settings')).toEqual([]);
});

test('Movie text: "Edit profiles" opens the profile popup and comes back with the list fresh', async ({
	page
}) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('edit-profiles').click();
	const profiles = page.getByTestId('text-profiles');
	await expect(profiles).toBeVisible();
	await profiles.getByTestId('profile-item-textless').click();
	await profiles.getByTestId('activate-profile').click();
	// Film 05 follows the active profile, so the question counts it.
	const apply = page.getByRole('dialog', { name: 'Apply to movies awaiting review' });
	await apply.getByRole('button', { name: 'New runs only' }).click();
	await profiles.getByTestId('cancel-profiles').click();

	const back = page.getByTestId('movie-text');
	await expect(back).toBeVisible();
	await expect(back.getByTestId('follow-active')).toHaveText('Active profile: Textless');
	await expect(back.getByTestId('profile-item-textless')).toContainText('Active');
	// The run is still sorted with Title only: it can be re-sorted from here.
	await expect(runLine(back)).toHaveText('Run 12 · Sorted with: Title only');
	await expect(page.getByTestId('movie-text-name')).toHaveText('Textless');
	await expect(page.getByTestId('review-run-meta')).toContainText('Text profile: Title only');
	await back.getByTestId('resort-run').click();
	await expect(page.getByText('Run 12: Re-sorted')).toBeVisible();
	await expect(runLine(back)).toHaveCount(0);
	await expect(page.getByTestId('review-run-meta')).not.toContainText('Text profile');
});

test('Movie text: a run that cannot be re-sorted says a rerun is required', async ({ page }) => {
	await resetBackend({ rerunRequired: true });
	const popup = await openOnRun(page);
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved', { exact: true })).toBeVisible();
	await expect(runLine(popup)).toHaveText(
		'Run 12: Rerun required (The run was made by an earlier version)'
	);
	await expect(popup.getByTestId('resort-run')).toHaveCount(0);
	// Nothing was re-sorted: the run keeps its profile, which the button no longer names.
	await expect(page.getByTestId('review-run-meta')).toContainText('Text profile: Title only');
});

test('Movie text: a movie page shows the two rows, and its popup changes them', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/movies/5');
	const profile = page.getByTestId('movie-text-profile');
	await expect(profile).toHaveText('Title only Active profile Change');
	await expect(page.getByTestId('movie-text-extra')).toHaveText('None');
	await profile.getByRole('button', { name: 'Change text settings' }).click();
	const popup = page.getByTestId('movie-text');
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('phrase-input').fill('Marvel Studios');
	await popup.getByTestId('phrase-add').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(profile).toHaveText('Textless Override Change');
	await expect(page.getByTestId('movie-text-extra')).toHaveText('Marvel Studios');
});

test('Movie text: the Library filter keeps movies with their own text settings', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await page.goto('/movies/5');
	await page.getByRole('button', { name: 'Change text settings' }).click();
	const popup = page.getByTestId('movie-text');
	await popup.getByTestId('phrase-input').fill('Pixar');
	await popup.getByTestId('phrase-add').click();
	await popup.getByTestId('save').click();
	await expect(page.getByText('Saved · Run 12: Re-sorted')).toBeVisible();

	await page.goto('/');
	await page.getByTestId('open-filters').click();
	const filter = page.getByTestId('filter-text');
	await filter.selectOption('custom');
	await expect(page).toHaveURL(/text=custom/);
	const tiles = page.getByTestId('movie-tile');
	await expect(tiles).toHaveCount(1);
	await expect(tiles).toContainText('Film 05');
	await filter.selectOption('any');
	await expect(tiles).not.toHaveCount(1);
});

test('Movie text: after a new active profile, the movies awaiting review can take it at once', async ({
	page
}) => {
	await resetBackend();
	const applies = countApplies(page);
	await signIn(page);
	await page.goto('/review');
	await page.getByTestId('text-profile-button').click();
	const profiles = page.getByTestId('text-profiles');
	await profiles.getByTestId('profile-item-textless').click();
	await profiles.getByTestId('activate-profile').click();
	const apply = page.getByRole('dialog', { name: 'Apply to movies awaiting review' });
	await expect(apply).toBeVisible();
	const ask = apply.getByTestId('apply-ask');
	await expect(ask).toContainText('Active profile: Textless');
	await expect(ask).toContainText('Movies without an override: 4');
	await apply.getByRole('button', { name: 'Apply', exact: true }).click();
	await expect(page.getByText('Re-sorted: 4 · Runs queued: 0')).toBeVisible();
	await expect(apply).toHaveCount(0);
	expect(applies()).toBe(1);

	// Back to Title only: the runs are sorted with Textless now, so it asks again, and
	// "New runs only" sends nothing.
	await profiles.getByTestId('profile-item-title_only').click();
	await profiles.getByTestId('activate-profile').click();
	await expect(apply).toBeVisible();
	await apply.getByRole('button', { name: 'New runs only' }).click();
	await expect(apply).toHaveCount(0);
	expect(applies()).toBe(1);
});

test('Movie text: nothing is asked when no movie awaiting review would change', async ({
	page
}) => {
	await resetBackend({ review: 'none' });
	await signIn(page);
	await page.goto('/review');
	await page.getByTestId('text-profile-button').click();
	const profiles = page.getByTestId('text-profiles');
	await profiles.getByTestId('profile-item-textless').click();
	await profiles.getByTestId('activate-profile').click();
	await expect(page.getByText('Active text profile: Textless')).toBeVisible();
	await expect(page.getByRole('dialog', { name: 'Apply to movies awaiting review' })).toHaveCount(
		0
	);
});

test('Movie text: a profile that is not active asks nothing, and its delete counts overrides', async ({
	page
}) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('edit-profiles').click();
	const profiles = page.getByTestId('text-profiles');
	await profiles.getByTestId('new-profile').click();
	await profiles.getByTestId('profile-name').fill('Title and studio');
	await profiles.getByTestId('save-profile').click();
	const custom = profiles.locator('[data-testid^="profile-item-custom-"]');
	await expect(custom).toHaveText('Title and studio');
	// Not active: its rules change only what it means.
	await profiles.getByTestId('rule-studio').getByText('Optional').click();
	await profiles.getByTestId('save-profile').click();
	await expect(profiles.getByTestId('save-profile')).toHaveCount(0);
	const apply = page.getByRole('dialog', { name: 'Apply to movies awaiting review' });
	await expect(apply).toHaveCount(0);
	await profiles.getByTestId('cancel-profiles').click();

	// Film 05 overrides with it; the profile then counts one movie.
	const back = page.getByTestId('movie-text');
	await back.locator('[data-testid^="profile-item-custom-"]').click();
	await back.getByTestId('save').click();
	await expect(back.locator('[data-testid^="profile-item-custom-"]')).toContainText('Override');
	await back.getByTestId('edit-profiles').click();
	await profiles.locator('[data-testid^="profile-item-custom-"]').click();
	await profiles.getByTestId('delete-profile').click();
	const confirm = page.getByRole('dialog', { name: 'Delete profile' });
	await expect(confirm.getByTestId('delete-overrides')).toHaveText(
		'Movies reverting to the active profile: 1'
	);
	await confirm.getByRole('button', { name: 'Delete' }).click();
	await expect(custom).toHaveCount(0);
	await profiles.getByTestId('cancel-profiles').click();
	// Film 05 returned to the active profile.
	await expect(back.getByTestId('follow-active')).toHaveAttribute('aria-pressed', 'true');
	await expect(page.getByTestId('movie-text-button')).toHaveText('Text profile: Title only');
});

test("Movie text: saving the active profile's rules asks about the movies awaiting review", async ({
	page
}) => {
	await resetBackend();
	const applies = countApplies(page);
	await signIn(page);
	await page.goto('/review');
	await page.getByTestId('text-profile-button').click();
	const profiles = page.getByTestId('text-profiles');
	await profiles.getByTestId('new-profile').click();
	await profiles.getByTestId('profile-name').fill('Title and studio');
	await profiles.getByTestId('save-profile').click();
	await profiles.getByTestId('activate-profile').click();
	const apply = page.getByRole('dialog', { name: 'Apply to movies awaiting review' });
	await apply.getByRole('button', { name: 'New runs only' }).click();
	await profiles.getByTestId('rule-studio').getByText('Optional').click();
	await profiles.getByTestId('save-profile').click();
	await expect(apply).toBeVisible();
	await expect(apply).toContainText('Active profile: Title and studio');
	await apply.getByRole('button', { name: 'New runs only' }).click();
	expect(applies()).toBe(0);
});

test('Movie text: at 390 px the popup fits and nothing scrolls sideways', async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('phrase-input').fill('A Pixar Film');
	await popup.getByTestId('phrase-add').click();
	const fits = await popup.evaluate((el) => el.scrollWidth <= el.clientWidth + 1);
	expect(fits).toBe(true);
	expect(await namesInSight(popup)).toEqual(['Active profile: Title only', 'Title only']);
	const edit = popup.getByRole('button', { name: 'Edit profiles' });
	await expect(edit).toHaveAttribute('title', 'Edit profiles');
	const round = (await edit.boundingBox())!;
	expect(Math.abs(round.width - round.height)).toBeLessThan(1);
	for (const id of ['phrase-add', 'save', 'cancel', 'edit-profiles']) {
		const box = await popup.getByTestId(id).boundingBox();
		expect(box && box.x >= 0 && box.x + box.width <= 390).toBe(true);
	}
});

test('Movie text: the open popup passes the axe check', async ({ page }) => {
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('phrase-add').click();
	await expect(popup.getByTestId('phrase-error')).toBeVisible();
	const result = await new AxeBuilder({ page }).include('[data-testid="movie-text"]').analyze();
	expect(result.violations.map((v) => v.id)).toEqual([]);
});

test('Movie text: at 390 px the button and "Rerun" share the line below the title', async ({
	page
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await resetBackend();
	await signIn(page);
	await page.goto('/review/12');
	await expect(page.getByTestId('preview')).toBeVisible();
	const own = (await page.getByTestId('movie-text-button').boundingBox())!;
	const rerun = (await page.getByTestId('rerun-movie').boundingBox())!;
	const title = (await page.getByRole('heading', { name: 'Film 05' }).boundingBox())!;
	expect(own.y).toBeGreaterThan(title.y + title.height - 1);
	expect(Math.abs(own.y - rerun.y)).toBeLessThan(2);
	expect(rerun.x + rerun.width).toBeLessThanOrEqual(390);
	const sideways = await page.evaluate(
		() => document.documentElement.scrollWidth > window.innerWidth + 1
	);
	expect(sideways).toBe(false);
});

test('Movie text: a failed save and a failed re-sort each say which', async ({ page }) => {
	await resetBackend();
	const popup = await openOnRun(page);
	const failure = popup.getByTestId('popup-failure');
	const why = 'The fake failed this request on purpose';
	await popup.getByTestId('profile-item-textless').click();
	await failNext('/api/movies/5/text-settings', 500, 'PUT');
	await popup.getByTestId('save').click();
	await expect(failure).toHaveText(`Not saved: ${why}`);
	// What was chosen is kept, to save again.
	await expect(popup.getByTestId('profile-item-textless')).toHaveAttribute('aria-pressed', 'true');
	await expect(popup.getByTestId('save')).toBeEnabled();

	// Another active profile leaves the run sorted with the old one.
	await popup.getByTestId('follow-active').click();
	// Nothing is unsaved any more, so nothing is "Not saved".
	await expect(failure).toHaveCount(0);
	await popup.getByTestId('edit-profiles').click();
	const profiles = page.getByTestId('text-profiles');
	await profiles.getByTestId('profile-item-textless').click();
	await profiles.getByTestId('activate-profile').click();
	await page.getByRole('button', { name: 'New runs only' }).click();
	await profiles.getByTestId('cancel-profiles').click();
	await failNext('/api/runs/12/resort', 500);
	await popup.getByTestId('resort-run').click();
	await expect(failure).toHaveText(`Not re-sorted: ${why}`);
	await expect(runLine(popup)).toHaveText('Run 12 · Sorted with: Title only');
});

test('Movie text: on a phone the rules and the additional text scroll as one, errors in sight', async ({
	page
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await resetBackend();
	const popup = await openOnRun(page);
	await popup.getByTestId('profile-item-textless').click();
	await popup.getByTestId('phrase-add').click();
	await expect(popup.getByTestId('phrase-error')).toBeInViewport();
	await popup.getByTestId('rule-title').scrollIntoViewIfNeeded();
	await expect(popup.getByTestId('phrase-input')).not.toBeInViewport();
	// The list stays at the top, and a failure above the foot, wherever the rest is.
	await expect(popup.getByTestId('edit-profiles')).toBeInViewport();
	await failNext('/api/movies/5/text-settings', 500, 'PUT');
	await popup.getByTestId('save').click();
	await expect(popup.getByTestId('popup-failure')).toBeInViewport();
});

test('Movie text: a failed save goes with the edits it was about', async ({ page }) => {
	await resetBackend();
	const popup = await openOnRun(page);
	const failure = popup.getByTestId('popup-failure');
	await popup.getByTestId('profile-item-textless').click();
	await failNext('/api/movies/5/text-settings', 500, 'PUT');
	await popup.getByTestId('save').click();
	await expect(failure).toContainText('Not saved:');

	await popup.getByTestId('edit-profiles').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Discard' }).click();
	const profiles = page.getByTestId('text-profiles');
	await expect(profiles).toBeVisible();
	await profiles.getByTestId('cancel-profiles').click();
	await expect(profiles).toHaveCount(0);
	await expect(popup.getByTestId('follow-active')).toHaveAttribute('aria-pressed', 'true');
	await expect(popup.getByTestId('save')).toBeDisabled();
	await expect(failure).toHaveCount(0);
});
