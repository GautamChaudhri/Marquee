// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { copyText, maskedKey } from './apiKey';

function secure(value: boolean) {
	Object.defineProperty(window, 'isSecureContext', { value, configurable: true });
}

afterEach(() => {
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

describe('the masked key', () => {
	it('shows only the last four characters', () => {
		expect(maskedKey('wXyZ')).toBe('••••••••••••wXyZ');
		expect(maskedKey('')).toBe('••••••••••••');
	});
});

describe('copying the key', () => {
	it('uses the clipboard where the page is a secure context', async () => {
		const writeText = vi.fn().mockResolvedValue(undefined);
		secure(true);
		Object.defineProperty(window.navigator, 'clipboard', {
			value: { writeText },
			configurable: true
		});
		expect(await copyText('the-key')).toBe(true);
		expect(writeText).toHaveBeenCalledWith('the-key');
	});

	it('falls back to a selection on plain http, and leaves nothing behind', async () => {
		secure(false);
		let copied = '';
		document.execCommand = vi.fn(() => {
			const area = document.querySelector('textarea')!;
			copied = area.value.slice(area.selectionStart, area.selectionEnd);
			return true;
		});
		expect(await copyText('the-key')).toBe(true);
		expect(copied).toBe('the-key');
		expect(document.querySelector('textarea')).toBeNull();
	});

	it('says so when neither way works', async () => {
		secure(false);
		document.execCommand = vi.fn(() => {
			throw new Error('not allowed');
		});
		expect(await copyText('the-key')).toBe(false);
		expect(document.querySelector('textarea')).toBeNull();
	});
});
