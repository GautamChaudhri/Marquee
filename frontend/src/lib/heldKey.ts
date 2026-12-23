/** What Enter and Space press while it has the focus. */
export const PRESSED = 'button, a, summary, [role="button"], [role="switch"]';

/** One press is one action: a focused button or link is not pressed again while Enter or Space
 *  is held down. A page listens for it on the window in the capture phase, ahead of its popups,
 *  which keep their keys to themselves. */
export function pressOnce(e: KeyboardEvent): void {
	if (!e.repeat || (e.key !== 'Enter' && e.key !== ' ')) return;
	if (e.target instanceof Element && e.target.closest(PRESSED)) e.preventDefault();
}
