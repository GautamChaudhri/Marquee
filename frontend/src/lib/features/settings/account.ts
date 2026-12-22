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

/** Why a new password (and its confirmation) is refused, or null. */
export function passwordProblem(password: string, confirm: string, username = ''): string | null {
	if (length(password) < PASSWORD_MIN) return `Password: ${PASSWORD_MIN} characters minimum`;
	if (length(password) > PASSWORD_MAX) return `Password: ${PASSWORD_MAX} characters maximum`;
	const name = username.trim();
	if (name && password.toLowerCase() === name.toLowerCase()) {
		return 'Password: Must differ from the username';
	}
	if (password !== confirm) return 'Confirm password: Does not match';
	return null;
}
