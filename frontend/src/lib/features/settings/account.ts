/** The administrator account's rules as the page checks them before asking the API, which
 *  checks them again and has the last word. The API's own messages
 *  say the same. */

export const USERNAME_MAX = 64;
export const PASSWORD_MIN = 8;
export const PASSWORD_MAX = 256;

/** Characters as the API counts them (code points, not UTF-16 units). */
function length(text: string): number {
	return [...text].length;
}

/** Why a username is refused, or null. */
export function usernameProblem(username: string): string | null {
	const name = username.trim();
	if (!name) return 'Username: Required';
	if (length(name) > USERNAME_MAX) return `Username: ${USERNAME_MAX} characters maximum`;
	return null;
}

/** Why a new password is refused, whatever its confirmation says, or null. */
export function newPasswordProblem(password: string, username = ''): string | null {
	if (length(password) < PASSWORD_MIN) return `Password: ${PASSWORD_MIN} characters minimum`;
	if (length(password) > PASSWORD_MAX) return `Password: ${PASSWORD_MAX} characters maximum`;
	const name = username.trim();
	if (name && password.toLowerCase() === name.toLowerCase()) {
		return 'Password: Must differ from the username';
	}
	return null;
}

/** Why a new password (and its confirmation) is refused, or null. */
export function passwordProblem(password: string, confirm: string, username = ''): string | null {
	const problem = newPasswordProblem(password, username);
	if (problem) return problem;
	return password === confirm ? null : 'Confirm password: Does not match';
}

/** What refuses a change of password, and the field it is about; `form` when it is about none
 *  of them (the API did not answer, or asks to wait). */
export interface PasswordRefusal {
	field: 'current' | 'next' | 'confirm' | 'form';
	message: string;
}

/** Why a change of password is not sent, or null. */
export function changeProblem(
	current: string,
	next: string,
	confirm: string,
	username = ''
): PasswordRefusal | null {
	if (!current) return { field: 'current', message: 'Current password: Required' };
	const message = passwordProblem(next, confirm, username);
	if (!message) return null;
	return { field: newPasswordProblem(next, username) ? 'next' : 'confirm', message };
}

/** The API's refusal: 401 for the current password, 422 for the new one. */
export function changeRefused(status: number, message: string): PasswordRefusal {
	return { field: status === 401 ? 'current' : status === 422 ? 'next' : 'form', message };
}
