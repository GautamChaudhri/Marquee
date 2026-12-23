import { expect, test } from './fixtures';
import { E2E_API_KEY, E2E_PASSWORD, E2E_USERNAME, FAKE_URL } from '../playwright.config';
import { failNext, resetBackend, signIn } from './helpers';

async function sessionCount(): Promise<number> {
	return ((await (await fetch(`${FAKE_URL}/__fake/sessions`)).json()) as { count: number }).count;
}

async function fillAccount(
	page: import('@playwright/test').Page,
	username: string,
	password: string,
	confirm = password
) {
	await page.getByLabel('Username').fill(username);
	await page.getByLabel('Password', { exact: true }).fill(password);
	await page.getByLabel('Confirm password').fill(confirm);
	await page.getByRole('button', { name: 'Create account' }).click();
}

test('a fresh instance sends every page to setup, where the first visitor makes the account', async ({
	page,
	browser
}) => {
	await resetBackend({ setup: 'fresh' });
	for (const path of ['/', '/activity', '/signin']) {
		await page.goto(path);
		await expect(page, path).toHaveURL(/\/setup(\?step=welcome)?$/);
	}
	await expect(page.getByTestId('reader-board')).toHaveText('Setup');
	await page.getByTestId('setup-begin').click();
	await expect(page).toHaveURL(/\/setup\?step=account$/);
	await expect(page.getByTestId('reader-board')).toHaveText('Step 1 of 5: Account');
	await expect(page.getByLabel('API key')).toHaveCount(0);

	await fillAccount(page, 'projectionist', 'a long password', 'a long passwore');
	await expect(page.getByRole('alert')).toHaveText('Confirm password: Does not match');
	await expect(page.getByLabel('Username')).toHaveValue('projectionist');
	await expect(page.getByLabel('Password', { exact: true })).toHaveValue('');
	await fillAccount(page, 'projectionist', 'short');
	await expect(page.getByRole('alert')).toHaveText('Password: 8 characters minimum');

	const before = await sessionCount();
	await fillAccount(page, 'projectionist', 'a long password');
	// Signed in by making it: setup goes on in the same browser.
	await expect(page).toHaveURL(/\/setup\?step=library$/);
	await expect(page.getByTestId('reader-board')).toHaveText('Step 2 of 5: Library');
	expect(await sessionCount()).toBe(before + 1);

	// The door has closed: another browser is sent to sign-in, never to setup.
	const other = await browser.newPage();
	await other.goto('/setup');
	await expect(other).toHaveURL(/\/signin$/);
	await other.close();

	// Back on the account step, the account is shown, not made again.
	await page.getByTestId('setup-back').click();
	await expect(page.getByTestId('setup-username')).toHaveText('projectionist');
	await expect(page.getByRole('button', { name: 'Create account' })).toHaveCount(0);
});

test('a second visitor whose page was open before the account was made is refused', async ({
	page
}) => {
	await resetBackend({ setup: 'fresh' });
	await page.goto('/setup?step=account');
	await expect(page.getByRole('button', { name: 'Create account' })).toBeVisible();
	// Someone else makes the account first.
	const made = await fetch(`${FAKE_URL}/api/setup/account`, {
		method: 'POST',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify({ username: 'first', password: 'first password' })
	});
	expect(made.status).toBe(201);
	await fillAccount(page, 'second', 'second password');
	await expect(page).toHaveURL(/\/signin$/);
});

test('an installation set up before accounts shows the account step only, and asks for the API key', async ({
	page
}) => {
	await resetBackend({ setup: 'updated' });
	await page.goto('/review');
	await expect(page).toHaveURL(/\/setup$/);
	await expect(page.getByTestId('reader-board')).toHaveText('Account');
	await expect(page.getByTestId('setup-back')).toHaveCount(0);
	// The step in the address changes nothing: there is only this one.
	await page.goto('/setup?step=sync');
	await expect(page.getByRole('button', { name: 'Create account' })).toBeVisible();
	await page.getByLabel('API key').fill('not-the-key');
	await fillAccount(page, 'owner', 'a long password');
	await expect(page.getByRole('alert')).toHaveText('API key: Invalid');
	await page.getByLabel('API key').fill(E2E_API_KEY);
	await fillAccount(page, 'owner', 'a long password');
	// Set up already: straight to the library, signed in.
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
});

test('the account card renames the account and changes the password', async ({ page }) => {
	await resetBackend();
	await signIn(page, '/settings?tab=general');
	const card = page.getByTestId('account-card');
	await expect(card.getByTestId('account-username')).toHaveText(E2E_USERNAME);
	await expect(card.getByTestId('account-password-changed')).toContainText('Changed:');

	await card.getByTestId('account-rename').click();
	await card.getByTestId('account-username-input').fill('  ');
	await card.getByTestId('account-rename-save').click();
	await expect(card.getByRole('alert')).toHaveText('Username: Required');
	await card.getByTestId('account-username-input').fill('Projectionist');
	await card.getByTestId('account-rename-save').click();
	await expect(card.getByTestId('account-username')).toHaveText('Projectionist');

	await card.getByTestId('account-password').click();
	const [current, typed, confirm] = [
		'Current password',
		'New password',
		'Confirm new password'
	].map((name) => card.getByLabel(name, { exact: true }));
	const note = 'Minimum length: 8 characters · On save: Other browsers are signed out';
	const save = card.getByTestId('account-password-save');
	await expect(typed).toHaveAccessibleDescription(note);
	/** The one field that is refused, and why. */
	const refused = async (field: typeof typed, why: string) => {
		await expect(card.getByTestId('account-password-error')).toHaveText(why);
		await expect(card.locator('[aria-invalid="true"]')).toHaveCount(1);
		await expect(field).toHaveAttribute('aria-invalid', 'true');
		await expect(field).toHaveAccessibleDescription(field === typed ? `${note} ${why}` : why);
	};
	await save.click();
	await refused(current, 'Current password: Required');
	await current.fill('anything');
	await typed.fill('short');
	await save.click();
	await refused(typed, 'Password: 8 characters minimum');
	await typed.fill('the next password');
	await save.click();
	await refused(confirm, 'Confirm password: Does not match');

	await card.getByTestId('account-current').fill('not the password');
	await card.getByTestId('account-new').fill('the next password');
	await card.getByTestId('account-confirm').fill('the next password');
	await card.getByTestId('account-password-save').click();
	// Refused here, on the page: a wrong current password is not a lost session.
	await expect(card.getByTestId('account-password-error')).toHaveText('Current password: Invalid');
	await refused(current, 'Current password: Invalid');
	await expect(page).toHaveURL(/\/settings/);

	// A failure that is about no field is said once, beside none of them.
	await failNext('/api/account/password', 500, 'PUT');
	await current.fill(E2E_PASSWORD);
	await save.click();
	await expect(card.getByTestId('account-password-error')).toContainText('on purpose');
	await expect(card.locator('[aria-invalid="true"]')).toHaveCount(0);

	await card.getByTestId('account-current').fill(E2E_PASSWORD);
	await card.getByTestId('account-password-save').click();
	await expect(card.getByTestId('account-password-form')).toHaveCount(0);
	await expect(page.getByText('Password: Changed')).toBeVisible();

	// This browser stays signed in; the new password signs in elsewhere, the old does not.
	await page.reload();
	await expect(card.getByTestId('account-username')).toHaveText('Projectionist');
	const answer = await fetch(`${FAKE_URL}/api/auth/sessions`, {
		method: 'POST',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify({ username: 'projectionist', password: E2E_PASSWORD })
	});
	expect(answer.status).toBe(401);
	const next = await fetch(`${FAKE_URL}/api/auth/sessions`, {
		method: 'POST',
		headers: { 'content-type': 'application/json' },
		body: JSON.stringify({ username: 'projectionist', password: 'the next password' })
	});
	expect(next.status).toBe(201);
});
