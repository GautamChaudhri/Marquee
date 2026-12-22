import { describe, expect, it } from 'vitest';
import { changeProblem, changeRefused, passwordProblem, usernameProblem } from './account';

describe('the account form', () => {
	it('needs a username of 1 to 64 characters, counted as the API counts them', () => {
		expect(usernameProblem('')).toBe('Username: Required');
		expect(usernameProblem('   ')).toBe('Username: Required');
		expect(usernameProblem(' owner ')).toBeNull();
		expect(usernameProblem('a'.repeat(64))).toBeNull();
		expect(usernameProblem('a'.repeat(65))).toBe('Username: 64 characters maximum');
		// Characters, not UTF-16 units: 64 film frames are 128 units.
		expect(usernameProblem('🎞'.repeat(64))).toBeNull();
	});

	it('needs a password of 8 to 256 characters, other than the username, typed twice', () => {
		expect(passwordProblem('short', 'short')).toBe('Password: 8 characters minimum');
		expect(passwordProblem('x'.repeat(257), 'x'.repeat(257))).toBe(
			'Password: 256 characters maximum'
		);
		expect(passwordProblem('Projectionist', 'Projectionist', ' projectionist ')).toBe(
			'Password: Must differ from the username'
		);
		expect(passwordProblem('a long password', 'a long passwore')).toBe(
			'Confirm password: Does not match'
		);
		expect(passwordProblem('a long password', 'a long password', 'owner')).toBeNull();
		expect(passwordProblem('🎞'.repeat(8), '🎞'.repeat(8))).toBeNull();
	});

	it('says which field a refused change of password is about', () => {
		expect(changeProblem('', 'short', 'other')).toEqual({
			field: 'current',
			message: 'Current password: Required'
		});
		expect(changeProblem('now', 'short', 'other')).toEqual({
			field: 'next',
			message: 'Password: 8 characters minimum'
		});
		expect(changeProblem('now', 'Projectionist', 'Projectionist', 'projectionist')?.field).toBe(
			'next'
		);
		expect(changeProblem('now', 'a long password', 'a long passwore')).toEqual({
			field: 'confirm',
			message: 'Confirm password: Does not match'
		});
		expect(changeProblem('now', 'a long password', 'a long password')).toBeNull();
		expect(changeRefused(401, 'Invalid current password.').field).toBe('current');
		expect(changeRefused(422, 'Password: 8 characters minimum').field).toBe('next');
		expect(changeRefused(429, 'Too many attempts.').field).toBe('form');
		expect(changeRefused(0, 'Web server unreachable.').field).toBe('form');
	});
});
