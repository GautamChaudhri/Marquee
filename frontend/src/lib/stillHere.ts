/** Whether the page a request was sent from is still the one open when its answer comes. Ask
 *  before the request, and look after it:
 *
 *      const here = stillHere();
 *      const result = await call(…);
 *      if (!here()) return;
 *
 *  A page is its path: another movie's page is another page, other filters of the same list
 *  are not. */
export function stillHere(): () => boolean {
	const from = globalThis.location?.pathname;
	return () => globalThis.location?.pathname === from;
}
