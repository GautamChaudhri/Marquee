import { describe, expect, it } from 'vitest';
import { MAX_CREDENTIAL, headerCredential } from './credential';

const of = (init: Record<string, string>) => headerCredential(new Headers(init));

describe('a header credential', () => {
	it('is none without either header, whatever else the request carries', () => {
		expect(of({})).toBeNull();
		expect(of({ cookie: 'marquee_session=mqs_x', 'x-api': 'k' })).toBeNull();
	});

	it('is read from a Bearer header first, then X-Api-Key, as the API reads them', () => {
		expect(of({ authorization: 'Bearer some-key' })).toEqual({ value: 'some-key' });
		expect(of({ authorization: 'bearer  some-key ' })).toEqual({ value: 'some-key' });
		expect(of({ 'x-api-key': ' some-key ' })).toEqual({ value: 'some-key' });
		expect(of({ authorization: 'Bearer first', 'x-api-key': 'second' })).toEqual({
			value: 'first'
		});
		// Another scheme is not a credential; X-Api-Key beside it still is.
		expect(of({ authorization: 'Basic dGVzdA==', 'x-api-key': 'k' })).toEqual({ value: 'k' });
	});

	it('is presented but unusable when nothing in it can be a credential', () => {
		const unusable: Record<string, string>[] = [
			{ authorization: 'Basic dGVzdA==' },
			{ authorization: 'Bearer' },
			{ authorization: 'Bearer    ' },
			{ 'x-api-key': '' },
			{ 'x-api-key': 'a'.repeat(MAX_CREDENTIAL + 1) },
			{ 'x-api-key': 'with\ttab' }
		];
		for (const init of unusable) {
			expect(of(init)).toEqual({ value: null });
		}
		expect(of({ 'x-api-key': 'a'.repeat(MAX_CREDENTIAL) })).toEqual({
			value: 'a'.repeat(MAX_CREDENTIAL)
		});
	});
});
