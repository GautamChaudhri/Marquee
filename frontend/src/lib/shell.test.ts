import { describe, expect, it } from 'vitest';
import { standsAlone } from './shell';

describe('pages without the shell', () => {
	it.each([null, '/signin', '/setup'])('%s stands alone', (route) => {
		expect(standsAlone(route)).toBe(true);
	});

	it.each(['/', '/settings', '/review/[runId]', '/reference'])('%s has the shell', (route) => {
		expect(standsAlone(route)).toBe(false);
	});
});
