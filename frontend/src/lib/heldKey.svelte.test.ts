import { afterEach, describe, expect, it } from 'vitest';
import { pressOnce } from './heldKey.ts';

/** Whether a key pressed on an element is stopped. */
function stopped(html: string, key: string, repeat: boolean): boolean {
	document.body.innerHTML = html;
	const target = document.querySelector('[data-on]')!;
	const event = new KeyboardEvent('keydown', { key, repeat, bubbles: true, cancelable: true });
	target.addEventListener('keydown', (e) => pressOnce(e as KeyboardEvent));
	target.dispatchEvent(event);
	return event.defaultPrevented;
}

describe('pressOnce', () => {
	afterEach(() => {
		document.body.innerHTML = '';
	});

	it('stops a held Enter or Space on what they press, not the first press', () => {
		for (const key of ['Enter', ' ']) {
			expect(stopped('<button data-on>Undo</button>', key, false)).toBe(false);
			expect(stopped('<button data-on>Undo</button>', key, true)).toBe(true);
			expect(stopped('<a href="/x"><b data-on>Open</b></a>', key, true)).toBe(true);
		}
	});

	it('leaves other held keys, and typing, alone', () => {
		expect(stopped('<button data-on>Undo</button>', 'ArrowDown', true)).toBe(false);
		expect(stopped('<input data-on />', ' ', true)).toBe(false);
	});
});
