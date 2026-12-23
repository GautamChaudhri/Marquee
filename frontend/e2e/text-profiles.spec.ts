import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { answers } from './checks';
import { expect, test } from './fixtures';
import { failNext, namesInSight, receivedBodies, resetBackend, signIn } from './helpers';

async function openFromReview(page: Page) {
	await signIn(page);
	await page.goto('/review');
	const button = page.getByTestId('text-profile-button');
	await expect(button).toHaveText('Text profile: Title only');
	await button.click();
	const popup = page.getByTestId('text-profiles');
	await expect(popup).toBeVisible();
	return popup;
}

function ruleOf(popup: import('@playwright/test').Locator, element: string) {
	return popup.getByTestId(`rule-${element}`);
}

test('Text profile: opens from Review on the active built-in, read only', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await expect(popup.getByRole('heading', { name: 'Text profiles' })).toBeVisible();
	await expect(popup.getByTestId('profile-title')).toHaveText('Title only');
	await expect(popup.getByTestId('profile-name')).toHaveCount(0);
	// "Active" is said once, on the active profile in the list.
	await expect(popup.getByTestId('active-badge')).toHaveCount(1);
	await expect(popup.getByTestId('profile-item-title_only')).toContainText('Active');
	// With no custom profile there is no "Custom" heading.
	await expect(popup.getByRole('heading', { name: 'Custom' })).toHaveCount(0);
	await expect(popup.getByRole('heading', { name: 'Built-in' })).toHaveCSS('font-weight', '600');
	await expect(ruleOf(popup, 'title')).toContainText('Required');
	await expect(ruleOf(popup, 'studio')).toContainText('Not allowed');
	await expect(
		ruleOf(popup, 'studio').getByRole('img', { name: 'Posters: 24 of 25' })
	).toBeVisible();
	await expect(ruleOf(popup, 'studio')).toContainText('96%');
	await expect(ruleOf(popup, 'rating')).toContainText('Not measured');
	await expect(ruleOf(popup, 'rating')).toContainText('PG-13, R');
	await expect(ruleOf(popup, 'title')).not.toContainText('Not measured');
	await expect(popup.getByText('Applies to: New runs')).toBeVisible();
	await expect(popup.getByTestId('duplicate-profile')).toBeVisible();
	for (const absent of ['delete-profile', 'save-profile', 'activate-profile']) {
		await expect(popup.getByTestId(absent)).toHaveCount(0);
	}
	await expect(popup.getByRole('radiogroup')).toHaveCount(0);
});

test('Text profile: Textless shows its reliability and can be set active', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('profile-item-textless').click();
	await expect(popup.getByTestId('profile-title')).toHaveText('Textless');
	await expect(popup.getByTestId('profile-reliability')).toHaveText('Reliability: 86%');
	await expect(ruleOf(popup, 'title')).toContainText('Not allowed');
	await popup.getByTestId('activate-profile').click();
	await expect(page.getByText('Active text profile: Textless')).toBeVisible();
	// The movies awaiting review follow the active profile: it asks whether they take it now.
	await page
		.getByRole('dialog', { name: 'Apply to movies awaiting review' })
		.getByRole('button', { name: 'New runs only' })
		.click();
	await expect(popup.getByTestId('profile-item-textless')).toContainText('Active');
	await expect(popup.getByTestId('activate-profile')).toHaveCount(0);
	await page.keyboard.press('Escape');
	await expect(popup).toHaveCount(0);
	const button = page.getByTestId('text-profile-button');
	await expect(button).toHaveText('Text profile: Textless');
	await expect(button).toBeFocused();
});

test('Text profile: a new profile needs a free name, then saves and can be set active', async ({
	page
}) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('new-profile').click();
	const name = popup.getByTestId('profile-name');
	await expect(name).toHaveValue('');
	await expect(name).toHaveAttribute('placeholder', 'Profile name');
	// It starts from Title only's rules, and other text takes two rules only.
	await expect(ruleOf(popup, 'title').getByTestId('rule-title-seg-required')).toBeChecked();
	await expect(ruleOf(popup, 'other').getByRole('radio')).toHaveCount(2);
	await expect(popup.getByTestId('duplicate-profile')).toHaveCount(0);
	await expect(popup.getByTestId('activate-profile')).toHaveCount(0);

	await popup.getByTestId('save-profile').click();
	await expect(popup.getByTestId('name-error')).toHaveText('Name: Required');
	await name.fill('TITLE ONLY');
	await expect(popup.getByTestId('name-error')).toHaveCount(0);
	await popup.getByTestId('save-profile').click();
	await expect(popup.getByTestId('name-error')).toHaveText('Name: Already in use');
	expect(await receivedBodies('/api/text-profiles')).toEqual([]);

	await name.fill('Title and rating');
	await ruleOf(popup, 'rating').getByText('Optional').click();
	await popup.getByTestId('save-profile').click();
	await expect(popup.getByRole('heading', { name: 'Custom' })).toBeVisible();
	const item = popup.locator('[data-testid^="profile-item-custom-"]');
	await expect(item).toHaveText('Title and rating');
	const [body] = await receivedBodies('/api/text-profiles');
	expect(body).toMatchObject({
		name: 'Title and rating',
		rules: { title: 'required', rating: 'optional', studio: 'not_allowed' }
	});
	// Saved: the field holds the name, and it can be set active.
	await expect(name).toHaveValue('Title and rating');
	await popup.getByTestId('activate-profile').click();
	await expect(page.getByText('Active text profile: Title and rating')).toBeVisible();
	await page
		.getByRole('dialog', { name: 'Apply to movies awaiting review' })
		.getByRole('button', { name: 'New runs only' })
		.click();
	await popup.getByTestId('cancel-profiles').click();
	await expect(page.getByTestId('text-profile-button')).toHaveText(
		'Text profile: Title and rating'
	);
});

test('Text profile: edit, discard, duplicate, and delete a custom profile', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Studio');
	await ruleOf(popup, 'studio').getByText('Optional').click();
	await popup.getByTestId('save-profile').click();
	const item = popup.locator('[data-testid^="profile-item-custom-"]');
	await expect(item).toHaveText('Studio');

	// An edit shows Save and hides Set as active.
	await ruleOf(popup, 'format').getByText('Required').click();
	await expect(popup.getByTestId('save-profile')).toBeVisible();
	await expect(popup.getByTestId('activate-profile')).toHaveCount(0);

	// Leaving with the edit unsaved asks; Cancel keeps it.
	await popup.getByTestId('profile-item-title_only').click();
	const ask = page.getByRole('dialog', { name: 'Discard changes' });
	await expect(ask).toBeVisible();
	await ask.getByRole('button', { name: 'Cancel' }).click();
	await expect(ruleOf(popup, 'format').getByTestId('rule-format-seg-required')).toBeChecked();
	// Escape asks too, and leaves the popup open.
	await page.keyboard.press('Escape');
	await expect(ask).toBeVisible();
	await ask.getByRole('button', { name: 'Cancel' }).click();
	await expect(popup).toBeVisible();

	// Saved, the edit stays.
	await popup.getByTestId('save-profile').click();
	await expect(popup.getByTestId('save-profile')).toHaveCount(0);
	const [, changed] = await receivedBodies('/api/text-profiles/3');
	expect(changed ?? (await receivedBodies('/api/text-profiles/3'))[0]).toMatchObject({
		rules: { format: 'required', studio: 'optional' }
	});

	// Another edit, then discarded by moving on.
	await ruleOf(popup, 'tagline').getByText('Optional').click();
	await popup.getByTestId('profile-item-textless').click();
	await page
		.getByRole('dialog', { name: 'Discard changes' })
		.getByRole('button', {
			name: 'Discard'
		})
		.click();
	await expect(popup.getByTestId('profile-title')).toHaveText('Textless');
	await item.click();
	await expect(ruleOf(popup, 'tagline').getByTestId('rule-tagline-seg-not_allowed')).toBeChecked();

	// Duplicate starts a new unsaved profile named "<name> copy".
	await popup.getByTestId('duplicate-profile').click();
	await expect(popup.getByTestId('profile-name')).toHaveValue('Studio copy');
	await expect(popup.getByTestId('draft-item')).toHaveText('Studio copy');
	await popup.getByTestId('save-profile').click();
	await expect(popup.locator('[data-testid^="profile-item-custom-"]')).toHaveCount(2);

	// Delete asks first, by the profile's name.
	await popup.getByTestId('delete-profile').click();
	const confirm = page.getByRole('dialog', { name: 'Delete profile' });
	await expect(confirm).toContainText('Profile: Studio copy');
	await confirm.getByRole('button', { name: 'Delete' }).click();
	await expect(popup.locator('[data-testid^="profile-item-custom-"]')).toHaveCount(1);
	await expect(popup.getByTestId('profile-title')).toHaveText('Title only');
});

test('Text profile: the rules are radio groups worked from the keyboard', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('new-profile').click();
	const title = popup.getByTestId('rule-title-seg-required');
	await title.focus();
	await page.keyboard.press('ArrowLeft');
	await expect(popup.getByTestId('rule-title-seg-optional')).toBeChecked();
	await expect(popup.getByTestId('rule-title-seg-optional')).toBeFocused();
});

test('Text profile: a failed load leaves the queue as it is, and the popup tries again', async ({
	page
}) => {
	await resetBackend();
	await signIn(page);
	await failNext('/api/text-profiles', 500, 'GET');
	await page.goto('/review');
	await expect(page.getByTestId('review-queue')).toBeVisible();
	const button = page.getByTestId('text-profile-button');
	await expect(button).toHaveText('Text profile');
	await button.click();
	await expect(page.getByTestId('text-profiles')).toBeVisible();
	await expect(page.getByTestId('profile-title')).toHaveText('Title only');
	await page.keyboard.press('Escape');
	await expect(button).toHaveText('Text profile: Title only');
});

test('Text profile: at 390 px the list sits above the rules and nothing scrolls sideways', async ({
	page
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await resetBackend();
	const popup = await openFromReview(page);
	expect(await namesInSight(popup)).toEqual(['Title only', 'Textless']);
	const add = popup.getByRole('button', { name: 'New profile' });
	await expect(add).toHaveAttribute('title', 'New profile');
	const round = (await add.boundingBox())!;
	expect(Math.abs(round.width - round.height)).toBeLessThan(1);
	await add.click();
	const list = await popup.getByTestId('profile-list').boundingBox();
	const rules = await popup.getByTestId('profile-rules').boundingBox();
	expect(list && rules && list.y + list.height <= rules.y).toBe(true);
	const detail = popup.getByTestId('profile-rules');
	const fits = await detail.evaluate((el) => el.scrollWidth <= el.clientWidth + 1);
	expect(fits).toBe(true);
	const box = await ruleOf(popup, 'other').boundingBox();
	expect(box && box.x >= 0 && box.x + box.width <= 390).toBe(true);
});

test('Text profile: the open popup passes the axe check', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	const built = await new AxeBuilder({ page }).include('[data-testid="text-profiles"]').analyze();
	expect(built.violations.map((v) => v.id)).toEqual([]);
	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('save-profile').click();
	const custom = await new AxeBuilder({ page }).include('[data-testid="text-profiles"]').analyze();
	expect(custom.violations.map((v) => v.id)).toEqual([]);
});

test('Text profile: each failure says what failed', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	const failure = popup.getByTestId('popup-failure');
	const why = 'The fake failed this request on purpose';

	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Studio');
	await failNext('/api/text-profiles', 500);
	await popup.getByTestId('save-profile').click();
	await expect(failure).toHaveText(`Not saved: ${why}`);
	await expect(popup.getByTestId('profile-name')).toHaveValue('Studio');
	await expect(popup.getByTestId('save-profile')).toBeEnabled();

	// Saved: the answer is all the list needs, so a list that cannot be read is no failure.
	await failNext('/api/text-profiles', 500, 'GET');
	await popup.getByTestId('save-profile').click();
	await expect(popup.getByTestId('profile-item-custom-3')).toHaveAttribute('aria-current', 'true');
	await expect(failure).toHaveCount(0);
	await expect(popup.getByTestId('draft-item')).toHaveCount(0);
	// Nothing is unsaved: another is shown without a question.
	await popup.getByTestId('profile-item-textless').click();
	await expect(popup.getByTestId('profile-title')).toHaveText('Textless');

	await failNext('/api/text-profiles/2/activate', 500);
	await popup.getByTestId('activate-profile').click();
	await expect(failure).toHaveText(`Not activated: ${why}`);
	await expect(popup.getByTestId('profile-item-title_only')).toContainText('Active');

	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Rating');
	await popup.getByTestId('save-profile').click();
	await popup.getByTestId('profile-item-custom-4').click();
	await failNext('/api/text-profiles/4', 500, 'DELETE');
	await popup.getByTestId('delete-profile').click();
	const ask = page.getByRole('dialog', { name: 'Delete profile' });
	await expect(ask.getByRole('button', { name: 'Delete' })).toHaveClass(/danger/);
	await ask.getByRole('button', { name: 'Delete' }).click();
	await expect(failure).toHaveText(`Not deleted: ${why}`);
	await expect(popup.getByTestId('profile-item-custom-4')).toBeVisible();
});

test('Text profile: movies awaiting review that cannot be counted are said, and asked for again', async ({
	page
}) => {
	await resetBackend();
	const popup = await openFromReview(page);
	const failure = popup.getByTestId('popup-failure');
	const again = failure.getByRole('button', { name: 'Try again' });
	const said = /^Failed to load movies awaiting review: The fake failed this request on purpose/;
	const question = page.getByRole('dialog', { name: 'Apply to movies awaiting review' });
	const count = '/api/review/text-profile';

	// "Set as active" itself succeeded, and says so.
	await popup.getByTestId('profile-item-textless').click();
	await failNext(count, 500, 'GET');
	await popup.getByTestId('activate-profile').click();
	await expect(failure).toHaveText(said);
	await expect(page.getByText('Active text profile: Textless')).toBeVisible();
	await expect(popup.getByTestId('profile-item-textless')).toContainText('Active');
	await expect(question).toHaveCount(0);

	// Asked again and refused again, then answered: the question comes.
	await failNext(count, 500, 'GET');
	const second = page.waitForResponse(`**${count}`);
	await again.click();
	expect((await second).status()).toBe(500);
	await expect(failure).toHaveText(said);
	await again.click();
	await expect(question).toBeVisible();
	await expect(failure).toHaveCount(0);
	await question.getByRole('button', { name: 'New runs only' }).click();

	// So it is after a save of the active profile's rules. With nothing to apply it to, "Try
	// again" ends there. Any other failure offers none.
	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Studio');
	await popup.getByTestId('save-profile').click();
	await popup.getByTestId('activate-profile').click();
	await question.getByRole('button', { name: 'New runs only' }).click();
	await popup.getByTestId('rule-tagline-seg-optional').check({ force: true });
	await failNext(count, 500, 'GET');
	await popup.getByTestId('save-profile').click();
	await expect(failure).toHaveText(said);
	await expect(page.getByText('Saved', { exact: true }).last()).toBeVisible();
	await expect(popup.getByTestId('cancel-profiles')).toHaveText('Close');
	await answers(page, `**${count}`, (body) => (body.count = 0));
	await again.click();
	await expect(failure).toHaveCount(0);
	await expect(question).toHaveCount(0);
	await popup.getByTestId('new-profile').click();
	await popup.getByTestId('profile-name').fill('Rating');
	await failNext('/api/text-profiles', 500);
	await popup.getByTestId('save-profile').click();
	await expect(failure).toHaveText('Not saved: The fake failed this request on purpose');
	await expect(again).toHaveCount(0);
});

test('Text profile: the way out names itself, Delete stands apart, and Save waits for a change', async ({
	page
}) => {
	await resetBackend();
	const popup = await openFromReview(page);
	// "Close" with nothing to lose, "Cancel" while something is not saved.
	const out = popup.getByTestId('cancel-profiles');
	await expect(out).toHaveText('Close');
	await popup.getByTestId('new-profile').click();
	await expect(out).toHaveText('Cancel');
	await popup.getByTestId('profile-name').fill('Studio');
	await popup.getByTestId('save-profile').click();
	await expect(out).toHaveText('Close');
	const remove = (await popup.getByTestId('delete-profile').boundingBox())!;
	const duplicate = (await popup.getByTestId('duplicate-profile').boundingBox())!;
	const cancel = (await popup.getByTestId('cancel-profiles').boundingBox())!;
	const main = (await popup.getByTestId('activate-profile').boundingBox())!;
	expect(remove.x + remove.width).toBeLessThan(duplicate.x);
	expect(duplicate.x).toBeLessThan(cancel.x);
	expect(cancel.x).toBeLessThan(main.x);

	// The active custom profile has nothing to save until something changes.
	await popup.getByTestId('activate-profile').click();
	await page.getByRole('button', { name: 'New runs only' }).click();
	await expect(popup.getByTestId('save-profile')).toBeDisabled();
	await expect(out).toHaveText('Close');
	await ruleOf(popup, 'format').getByText('Optional').click();
	await expect(popup.getByTestId('save-profile')).toBeEnabled();
	await expect(out).toHaveText('Cancel');
	await popup.getByTestId('cancel-profiles').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Discard' }).click();
	await expect(popup).toHaveCount(0);
});

test('Text profile: the rules fit their column at every popup width', async ({ page }) => {
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('new-profile').click();
	for (const width of [1440, 860, 780, 600, 390]) {
		await page.setViewportSize({ width, height: 844 });
		const over = await popup.getByTestId('profile-rules').evaluate((box) => {
			const right = box.getBoundingClientRect().right;
			return Math.max(
				...[...box.querySelectorAll('*')].map((el) => el.getBoundingClientRect().right - right)
			);
		});
		expect(over, `${width} px`).toBeLessThanOrEqual(1);
	}
});

test('Text profile: on a phone a refused name is shown, and the focus is never behind the list', async ({
	page
}) => {
	// As short as with the keyboard up, so the name scrolls out of sight.
	await page.setViewportSize({ width: 390, height: 560 });
	await resetBackend();
	const popup = await openFromReview(page);
	await popup.getByTestId('new-profile').click();
	const name = popup.getByTestId('profile-name');
	const bar = popup.getByRole('navigation', { name: 'Profiles' });
	/** How far the focused control reaches up behind the list; a radio is drawn as its option. */
	const behind = async () => {
		const edge = (await bar.boundingBox())!;
		const top = await page.evaluate(() => {
			const at = document.activeElement!;
			return (at.closest('label') ?? at).getBoundingClientRect().top;
		});
		return edge.y + edge.height - top;
	};
	for (const [typed, problem] of [
		['', 'Name: Required'],
		['Title only', 'Name: Already in use']
	]) {
		await name.fill(typed);
		await ruleOf(popup, 'other').scrollIntoViewIfNeeded();
		await expect(name).not.toBeInViewport();
		await popup.getByTestId('save-profile').click();
		await expect(name).toBeFocused();
		await expect(name).toBeInViewport({ ratio: 1 });
		await expect(popup.getByTestId('name-error')).toHaveText(problem);
		await expect(popup.getByTestId('name-error')).toBeInViewport({ ratio: 1 });
		expect(await behind()).toBeLessThanOrEqual(0);
	}
	// From the last rule back up to the name.
	await ruleOf(popup, 'other').getByRole('radio', { checked: true }).focus();
	for (let i = 0; i < 20 && !(await name.evaluate((el) => el === document.activeElement)); i++) {
		await page.keyboard.press('Shift+Tab');
		expect(await behind(), `step ${i}`).toBeLessThanOrEqual(0);
	}
	await expect(name).toBeFocused();
});
