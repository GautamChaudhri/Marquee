/** A request that changes something must come from this site's own pages. */
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

export function isSafeMethod(method: string): boolean {
	return SAFE_METHODS.has(method.toUpperCase());
}

/** Whether the browser says the request came from a page of `url`'s origin. A request with
 *  neither an Origin nor a Sec-Fetch-Site header (not a browser) is not same-origin. */
export function isSameOrigin(request: Request, url: URL): boolean {
	const site = request.headers.get('sec-fetch-site');
	if (site !== null && site !== 'same-origin') return false;
	const origin = request.headers.get('origin');
	if (origin !== null) return origin === url.origin;
	return site === 'same-origin';
}

/** The refusal of a change that did not come from this site's own pages. Most often the page
 *  itself was opened at another address, so it names the one that works. */
export function wrongOrigin(url: URL): string {
	return `Request refused: it did not come from Marquee's address, ${url.origin} (MARQUEE_WEB_ORIGIN).`;
}

/** The refusal of a form a page sent through `use:enhance` (sign-in, setup), in the shape
 *  SvelteKit's client reads, so the form shows the message where it shows its others. */
export function refusedForm(message: string): Response {
	const data = JSON.stringify([{ message: 1 }, message]);
	return Response.json({ type: 'failure', status: 403, data }, { status: 403 });
}
