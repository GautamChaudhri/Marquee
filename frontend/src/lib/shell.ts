/** Which pages stand alone, without the app's navigation and top bar: sign-in, setup, and an
 *  address with no page (it has no route). The layout draws by it, and so does the error page,
 *  which brings its own frame where there is no shell. */
const ALONE = new Set(['/signin', '/setup']);

export function standsAlone(routeId: string | null): boolean {
	return routeId === null || ALONE.has(routeId);
}
