/** The API key card's pieces that need no component. */

const DOTS = '••••••••••••';

/** The key as the card shows it before Show: dots, then its last four characters when the
 *  API gave them (it gives none for a key of eight characters or fewer). */
export function maskedKey(hint: string): string {
	return hint ? `${DOTS}${hint}` : DOTS;
}

/** Copy `text` to the clipboard without showing it: the clipboard API where the page is a
 *  secure context, otherwise a selection in an element the owner never sees. False when
 *  neither worked. */
export async function copyText(text: string, doc: Document = document): Promise<boolean> {
	const clipboard = doc.defaultView?.navigator.clipboard;
	if (doc.defaultView?.isSecureContext && clipboard?.writeText) {
		try {
			await clipboard.writeText(text);
			return true;
		} catch {
			// Fall through to the selection.
		}
	}
	const area = doc.createElement('textarea');
	area.value = text;
	area.setAttribute('readonly', '');
	area.setAttribute('aria-hidden', 'true');
	area.style.position = 'fixed';
	area.style.top = '-1000px';
	area.style.opacity = '0';
	doc.body.appendChild(area);
	const focused = doc.activeElement as HTMLElement | null;
	try {
		area.select();
		return doc.execCommand('copy');
	} catch {
		return false;
	} finally {
		area.remove();
		focused?.focus?.();
	}
}
