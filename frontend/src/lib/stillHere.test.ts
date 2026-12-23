import { afterEach, expect, it, vi } from 'vitest';
import { stillHere } from './stillHere';

afterEach(() => vi.unstubAllGlobals());

it('says whether the page asked from is still open, whatever its filters', () => {
	vi.stubGlobal('location', { pathname: '/movies/5', search: '' });
	const here = stillHere();
	expect(here()).toBe(true);
	vi.stubGlobal('location', { pathname: '/movies/5', search: '?q=heat' });
	expect(here()).toBe(true);
	vi.stubGlobal('location', { pathname: '/movies/1', search: '' });
	expect(here()).toBe(false);
});
