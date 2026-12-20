import { describe, expect, it } from 'vitest';
import { providerLabel, reportLine, sourceCounts, sourceText } from './source.ts';

describe('poster sources', () => {
	it('names each source the way Marquee writes it', () => {
		expect(providerLabel('tmdb')).toBe('TMDB');
		expect(providerLabel('fanart')).toBe('fanart.tv');
		expect(providerLabel('mediux')).toBe('Mediux');
		expect(providerLabel(undefined)).toBe('TMDB');
	});

	it('says the source, and the creator where there is one', () => {
		expect(sourceText('mediux', 'sexten')).toBe('Source: Mediux · Creator: sexten');
		expect(sourceText('tmdb', null)).toBe('Source: TMDB');
	});

	it('counts the sources present, in order', () => {
		const items = [{ provider: 'mediux' }, { provider: 'tmdb' }, { provider: 'mediux' }, {}];
		expect(sourceCounts(items)).toEqual([
			{ provider: 'tmdb', count: 2 },
			{ provider: 'mediux', count: 2 }
		]);
	});

	it('words each source report once', () => {
		expect(reportLine('fanart', { state: 'skipped', reason: 'No project key' })).toBe(
			'fanart.tv: Not asked (No project key)'
		);
		expect(reportLine('mediux', { state: 'failed', reason: 'Mediux answered HTTP 503' })).toBe(
			'Mediux: Failed (Mediux answered HTTP 503)'
		);
		expect(reportLine('tmdb', { state: 'asked', found: 60, downloaded: 58, errors: 2 })).toBe(
			'TMDB: Found 60 · Downloaded 58 · Errors: 2'
		);
	});
});
