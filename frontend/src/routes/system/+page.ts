import { redirect } from '@sveltejs/kit';

/** The System page is now the Settings page's last tab; old links land there. */
export function load(): never {
	redirect(307, '/settings?tab=system');
}
