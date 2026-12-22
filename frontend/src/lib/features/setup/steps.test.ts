import { describe, expect, it } from 'vitest';
import {
	boardLine,
	hrefFor,
	landing,
	missingLine,
	next,
	previous,
	stepFromParam,
	unmet,
	type Requirement
} from './steps.ts';

const ALL: Requirement[] = ['account', 'radarr', 'library_folders', 'tmdb'];

describe('the reader board', () => {
	it('says Setup on Welcome and the step number after it', () => {
		expect(boardLine('welcome')).toBe('Setup');
		expect(boardLine('account')).toBe('Step 1 of 5: Account');
		expect(boardLine('library')).toBe('Step 2 of 5: Library');
		expect(boardLine('sources')).toBe('Step 3 of 5: Poster sources');
		expect(boardLine('posters')).toBe('Step 4 of 5: Posters');
		expect(boardLine('sync')).toBe('Step 5 of 5: First sync');
	});
});

describe('where a visit lands', () => {
	it('opens Welcome on a fresh instance, and the step asked for there', () => {
		expect(landing(null, ALL)).toBe('welcome');
		expect(landing('welcome', ALL)).toBe('welcome');
		expect(landing('account', ALL)).toBe('account');
	});

	it('never opens a step whose earlier steps are not done', () => {
		expect(landing('library', ALL)).toBe('account');
		expect(landing('sync', ALL)).toBe('account');
		expect(landing('sources', ['radarr', 'tmdb'])).toBe('library');
		expect(landing('posters', ['tmdb'])).toBe('sources');
	});

	it('resumes at the first step whose needs are unmet', () => {
		expect(landing(null, ['radarr', 'library_folders', 'tmdb'])).toBe('library');
		expect(landing(null, ['library_folders'])).toBe('library');
		expect(landing(null, ['tmdb'])).toBe('sources');
	});

	it('resumes at the last step once all four are in place', () => {
		expect(landing(null, [])).toBe('posters');
		expect(landing('sync', [])).toBe('sync');
		expect(landing('posters', [])).toBe('posters');
		expect(landing('account', [])).toBe('account');
	});

	it('keeps a step whose own needs are unmet, so it can be done there', () => {
		expect(landing('library', ['radarr', 'tmdb'])).toBe('library');
		expect(landing('sources', ['tmdb'])).toBe('sources');
	});
});

describe('what a step still needs', () => {
	it('lists only its own needs, in the API words', () => {
		expect(unmet('library', ALL)).toEqual(['radarr', 'library_folders']);
		expect(unmet('posters', ALL)).toEqual([]);
		expect(missingLine(unmet('library', ALL))).toBe('Missing: Radarr connection, library folders.');
		expect(missingLine(['tmdb'])).toBe('Missing: TMDB connection.');
		expect(missingLine([])).toBeNull();
	});
});

describe('moving between steps', () => {
	it('reads the step from the address and refuses others', () => {
		expect(stepFromParam('library')).toBe('library');
		expect(stepFromParam('LIBRARY')).toBeNull();
		expect(stepFromParam('toString')).toBeNull();
		expect(stepFromParam(null)).toBeNull();
	});

	it('knows the step before and after', () => {
		expect(previous('welcome')).toBeNull();
		expect(previous('account')).toBe('welcome');
		expect(next('posters')).toBe('sync');
		expect(next('sync')).toBeNull();
		expect(hrefFor('sources')).toBe('/setup?step=sources');
	});
});
