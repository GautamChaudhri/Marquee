import { describe, expect, it } from 'vitest';
import { safeNext, sessionCookie } from './session';

describe('where sign-in goes next', () => {
	it('keeps a path of this site, with its query and fragment', () => {
		expect(safeNext('/movies/3?x=1')).toBe('/movies/3?x=1');
		expect(safeNext('/activity')).toBe('/activity');
		expect(safeNext('/review/12?from=queue#panel')).toBe('/review/12?from=queue#panel');
		expect(safeNext('/movies/../activity')).toBe('/activity');
	});

	it('never leaves this site', () => {
		for (const away of [
			null,
			'',
			'x',
			'https://elsewhere.test/',
			'http://localhost:3000/movies/3',
			'//elsewhere.test',
			'///elsewhere.test',
			'/\\elsewhere.test',
			'/\\/elsewhere.test',
			'\\\\elsewhere.test',
			'/\t/elsewhere.test',
			'/\t\t/elsewhere.test',
			'/\n/elsewhere.test',
			'/\r/elsewhere.test',
			'/movies/3\r\nSet-Cookie: x=1',
			'/\u0000/elsewhere.test',
			'/\u007f/elsewhere.test',
			'/\u0085/elsewhere.test',
			'javascript:alert(1)',
			'/.//elsewhere.test',
			'/..//elsewhere.test',
			'/x/..//elsewhere.test'
		]) {
			const next = safeNext(away);
			expect.soft(next, JSON.stringify(away)).toBe('/');
		}
	});

	it('does not go back to sign-in', () => {
		expect(safeNext('/signin')).toBe('/');
		expect(safeNext('/signin?next=/')).toBe('/');
		expect(safeNext('/signin/')).toBe('/');
	});

	it('does not go to setup, which is finished once anyone signs in', () => {
		expect(safeNext('/setup')).toBe('/');
		expect(safeNext('/setup?step=2')).toBe('/');
		expect(safeNext('/x/../setup/')).toBe('/');
	});

	it('gives only an answer a browser resolves to this site', () => {
		const base = 'http://localhost:3000';
		for (const given of ['/%09/elsewhere.test', '/%2F%2Felsewhere.test', '/a//b', '/movies/3#x']) {
			const next = safeNext(given);
			expect(next.startsWith('/') && !next.startsWith('//'), given).toBe(true);
			expect(new URL(next, base).origin, given).toBe(base);
			expect(
				[...next].some((c) => c.charCodeAt(0) < 0x20 || c === '\\'),
				given
			).toBe(false);
		}
	});
});

describe('the session cookie', () => {
	it('is named for the port, since a browser shares cookies between the ports of a host', () => {
		const at = (address: string) => sessionCookie(new URL(address));
		expect(at('http://nas.lan:3000')).toBe('marquee_session_3000');
		expect(at('http://nas.lan:3001')).toBe('marquee_session_3001');
		expect(at('https://marquee.example.org')).toBe('marquee_session');
	});
});
