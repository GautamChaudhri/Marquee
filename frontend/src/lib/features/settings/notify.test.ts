import { describe, expect, it } from 'vitest';
import type { NotificationEvents, NotificationTarget } from '#lib/api/types.ts';
import {
	ACTIVITY_ROWS,
	addressPlaceholder,
	canSaveAddress,
	EVENT_KEYS,
	eventChanges,
	eventLabel,
	lastLine,
	PROBLEM_ROWS,
	targetState
} from './notify.ts';

const EVENTS: NotificationEvents = {
	failed_run: true,
	failed_write: true,
	failed_backup: true,
	lost_connection: true,
	worker_stopped: true,
	ready_for_review: false,
	policy_write: false
};

function target(changes: Partial<NotificationTarget> = {}): NotificationTarget {
	return {
		kind: 'discord',
		set: true,
		hint: '4f2a',
		readable: true,
		last_at: null,
		last_outcome: null,
		...changes
	};
}

describe('the events', () => {
	it('are five problems and two activities, every one once', () => {
		expect(PROBLEM_ROWS).toHaveLength(5);
		expect(ACTIVITY_ROWS).toHaveLength(2);
		expect(new Set(EVENT_KEYS)).toEqual(new Set(Object.keys(EVENTS)));
		expect(eventLabel('policy_write')).toBe('Poster written by the deploy policy');
	});

	it('a save sends only the switches that changed', () => {
		expect(eventChanges(EVENTS, { ...EVENTS })).toEqual({});
		expect(eventChanges(EVENTS, { ...EVENTS, failed_run: false, policy_write: true })).toEqual({
			failed_run: false,
			policy_write: true
		});
	});
});

describe('a destination', () => {
	it('can be saved only after a delivered test of exactly the typed address', () => {
		expect(canSaveAddress('', null)).toBe(false);
		expect(canSaveAddress('https://a', null)).toBe(false);
		expect(canSaveAddress(' https://a ', 'https://a')).toBe(true);
		expect(canSaveAddress('https://b', 'https://a')).toBe(false);
	});

	it('reads as not set, on, or unreadable', () => {
		expect(targetState(target({ set: false })).label).toBe('Not set');
		expect(targetState(target())).toEqual({ label: 'On', tone: 'good' });
		expect(targetState(target({ readable: false }))).toEqual({
			label: 'Address unreadable',
			tone: 'bad'
		});
	});

	it('says its last message, or none', () => {
		expect(lastLine(target())).toBe('Last message: None');
		expect(
			lastLine(target({ last_at: '2026-12-17T10:00:00Z', last_outcome: 'Delivered' }))
		).toMatch(/^Last message: .+ · Delivered$/);
	});

	it('names the stored address by its last characters only', () => {
		expect(addressPlaceholder(target())).toBe('Unchanged, ends in 4f2a');
		expect(addressPlaceholder(target({ set: false, hint: null, kind: 'webhook' }))).toBe(
			'https://…'
		);
	});
});
