import { describe, expect, it } from 'vitest';
import { detailOf, messageFor } from './errors';

describe('error messages', () => {
	it('shows the backend detail with a capital, and no period after one phrase', () => {
		expect(messageFor(409, { detail: 'the run has no pick' })).toBe('The run has no pick');
		expect(messageFor(404, { detail: 'movie not found' })).toBe('Movie not found');
		expect(messageFor(409, { detail: 'Done already.' })).toBe('Done already');
		expect(messageFor(409, { detail: 'the file changed. sync first.' })).toBe(
			'The file changed. sync first.'
		);
	});

	it('turns a validation list into fields and what is wrong with them', () => {
		const error = {
			detail: [
				{ loc: ['query', 'width'], msg: 'Input should be 160, 320 or 640', type: 'enum' },
				{ loc: ['body'], msg: 'Field required' }
			]
		};
		expect(messageFor(422, error)).toBe('Width: Input should be 160, 320 or 640; Field required');
	});

	it('describes the status when there is no detail, and never shows raw JSON', () => {
		expect(messageFor(0, new TypeError('Failed to fetch'))).toMatch(/unreachable/i);
		expect(messageFor(502)).toBe('API unreachable');
		expect(messageFor(504, 'gateway text')).toBe('API timed out');
		expect(messageFor(500, { error: 'x' })).toBe('API error 500');
		expect(messageFor(418)).toBe('Request failed 418');
		for (const status of [0, 400, 401, 403, 404, 409, 413, 422, 429, 500, 502, 503, 504]) {
			expect(messageFor(status, { detail: '' })).not.toMatch(/[{}[\]"]/);
		}
	});

	it('words each status it knows', () => {
		const words: [number, string][] = [
			[0, 'Web server unreachable. Check the connection.'],
			[400, 'Invalid request'],
			[403, 'Request refused'],
			[404, 'Not found'],
			[409, 'Action not available in the current state'],
			[413, 'Request too large'],
			[422, 'Invalid request'],
			[429, 'Too many requests. Try again later.'],
			[502, 'API unreachable'],
			[503, 'API not ready'],
			[504, 'API timed out']
		];
		for (const [status, message] of words) expect(messageFor(status)).toBe(message);
		expect(messageFor(422, { detail: [{ loc: ['query', 'page'] }] })).toBe('Page: Invalid value');
	});

	it('finds no detail in what has none', () => {
		for (const value of [null, undefined, 'text', 3, {}, { detail: 7 }, { detail: [] }]) {
			expect(detailOf(value)).toBeNull();
		}
	});
});
