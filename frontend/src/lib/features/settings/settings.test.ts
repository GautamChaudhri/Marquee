import { describe, expect, it } from 'vitest';
import type { Connection } from '#lib/api/types.ts';
import {
	canSave,
	formFingerprint,
	isDirty,
	keyRequired,
	needsAttention,
	resultLine,
	sameOrigin,
	keyPlaceholder,
	statusView,
	tabFromParam,
	type ConnectionForm
} from './settings';

function radarr(overrides: Partial<Connection> = {}): Connection {
	return {
		id: 1,
		kind: 'radarr',
		name: 'Radarr',
		address: 'http://radarr.test:7878',
		key_set: true,
		key_hint: '4f2a',
		status: 'connected',
		detail: null,
		checked_at: '2026-12-15T10:00:00Z',
		app_version: '7.0.3',
		folders: [],
		env_ignored: false,
		...overrides
	};
}

describe('the tab in the address', () => {
	it('opens a known tab and falls back to Connections', () => {
		expect(tabFromParam('system')).toBe('system');
		expect(tabFromParam('connections')).toBe('connections');
		expect(tabFromParam(null)).toBe('connections');
		expect(tabFromParam('engine')).toBe('connections');
		expect(tabFromParam('SYSTEM')).toBe('connections');
	});
});

describe('a status in words', () => {
	it('gives each status a word and a tone', () => {
		expect(statusView('connected')).toEqual({ label: 'Connected', tone: 'good' });
		expect(statusView('unreachable')).toEqual({ label: 'Unreachable', tone: 'bad' });
		expect(statusView('key_refused')).toEqual({ label: 'Key refused', tone: 'bad' });
		expect(statusView('key_unreadable').tone).toBe('bad');
		expect(statusView('not_set')).toEqual({ label: 'Not set', tone: 'muted' });
		expect(statusView('checking')).toEqual({ label: 'Checking', tone: 'muted' });
	});

	it('shows only the last four characters of a secret', () => {
		const stored = { key_set: true, key_hint: '4f2a' };
		expect(keyPlaceholder(stored, false)).toBe('Unchanged, ends in 4f2a');
		expect(keyPlaceholder({ key_set: true, key_hint: null }, false)).toBe('Unchanged');
		// A key must be typed: no stored key, or the address moved elsewhere.
		expect(keyPlaceholder({ key_set: false, key_hint: null }, true)).toBe('');
		expect(keyPlaceholder(stored, true)).toBe('');
	});

	it('says a test result in one line', () => {
		expect(
			resultLine({ status: 'connected', detail: null, app_version: '7.0.3', folders: [] })
		).toBe('Connected. Version: 7.0.3');
		expect(
			resultLine({
				status: 'key_refused',
				detail: 'Radarr refused the API key (HTTP 401)',
				app_version: null,
				folders: null
			})
		).toBe('Key refused: Radarr refused the API key (HTTP 401)');
	});
});

describe('save needs a passed test of the values in the form', () => {
	const form: ConnectionForm = { name: 'Radarr', address: 'http://radarr.test', key: 'k-1234' };

	it('is off until a test passes', () => {
		expect(canSave(form, null, { needsKey: true })).toBe(false);
		expect(canSave(form, formFingerprint(form), { needsKey: true })).toBe(true);
	});

	it('is off again after any field changes', () => {
		const passed = formFingerprint(form);
		expect(canSave({ ...form, address: 'http://other.test' }, passed, { needsKey: true })).toBe(
			false
		);
		expect(canSave({ ...form, key: 'k-12345' }, passed, { needsKey: true })).toBe(false);
		expect(canSave({ ...form, name: 'Home' }, passed, { needsKey: true })).toBe(false);
	});

	it('ignores spaces around the name and the address, not in the key', () => {
		const passed = formFingerprint(form);
		expect(canSave({ ...form, address: ' http://radarr.test ' }, passed, { needsKey: true })).toBe(
			true
		);
		expect(canSave({ ...form, key: ' k-1234' }, passed, { needsKey: true })).toBe(false);
	});

	it('needs a key only where none is stored', () => {
		const noKey = { ...form, key: '' };
		expect(canSave(noKey, formFingerprint(noKey), { needsKey: true })).toBe(false);
		expect(canSave(noKey, formFingerprint(noKey), { needsKey: false })).toBe(true);
	});

	it('knows when the form differs from what is stored', () => {
		const stored = radarr();
		const same = { name: 'Radarr', address: 'http://radarr.test:7878', key: '' };
		expect(isDirty(same, stored)).toBe(false);
		expect(isDirty({ ...same, key: 'x' }, stored)).toBe(true);
		expect(isDirty({ ...same, address: 'http://radarr.test' }, stored)).toBe(true);
	});
});

describe('the side menu mark', () => {
	it('marks Settings when a stored connection failed its last check', () => {
		expect(needsAttention([radarr()])).toBe(false);
		expect(needsAttention([radarr({ status: 'unreachable' })])).toBe(true);
		expect(needsAttention([radarr({ status: 'key_unreadable' })])).toBe(true);
		expect(needsAttention([radarr({ status: 'unchecked' })])).toBe(false);
		// A kind with nothing stored is a fresh install, not a failure.
		expect(needsAttention([radarr({ id: null, status: 'not_set' })])).toBe(false);
	});
});

describe('a stored key is reused only at its own address', () => {
	it('compares scheme, host, and port, not the path', () => {
		expect(sameOrigin('http://radarr.test:7878', 'http://radarr.test:7878/radarr')).toBe(true);
		expect(sameOrigin('http://radarr.test', 'http://radarr.test:80/')).toBe(true);
		expect(sameOrigin('http://radarr.test:7878', 'http://other.test:7878')).toBe(false);
		expect(sameOrigin('http://radarr.test:7878', 'http://radarr.test:7879')).toBe(false);
		expect(sameOrigin('http://radarr.test:7878', 'https://radarr.test:7878')).toBe(false);
		expect(sameOrigin('http://radarr.test', 'not an address')).toBe(false);
	});

	it('asks for the key again when the address moves', () => {
		const stored = radarr();
		const form = { name: 'Radarr', address: 'http://radarr.test:7878/radarr', key: '' };
		expect(keyRequired(form, stored)).toBe(false);
		expect(keyRequired({ ...form, address: 'http://other.test:7878' }, stored)).toBe(true);
		expect(keyRequired(form, { ...stored, key_set: false })).toBe(true);
		expect(keyRequired({ ...form, address: '' }, { ...stored, kind: 'tmdb', address: null })).toBe(
			false
		);
	});
});
