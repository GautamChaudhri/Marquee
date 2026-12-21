import { describe, expect, it } from 'vitest';
import type { ProcessorInfo } from '#lib/api/types.ts';
import { processorNotes, processorOptions } from './processor.ts';

function info(overrides: Partial<ProcessorInfo> = {}, gpu = true): ProcessorInfo {
	return {
		value: 'auto',
		choices: [
			{ value: 'auto', label: 'Automatic', available: true },
			{
				value: 'nvidia',
				label: gpu ? 'NVIDIA GPU (GeForce RTX 3070)' : 'NVIDIA GPU',
				available: gpu
			},
			{ value: 'cpu', label: 'CPU', available: true }
		],
		effective: gpu ? 'NVIDIA GPU (GeForce RTX 3070)' : 'CPU',
		error: null,
		gpu_name: gpu ? 'GeForce RTX 3070' : null,
		reported: true,
		checked_at: '2026-12-21T10:00:00Z',
		...overrides
	};
}

describe('processorOptions', () => {
	it('offers the GPU by name where the worker found one', () => {
		expect(processorOptions(info()).map((o) => o.label)).toEqual([
			'Automatic',
			'NVIDIA GPU (GeForce RTX 3070)',
			'CPU'
		]);
	});

	it('offers only Automatic and the CPU without a usable GPU', () => {
		expect(processorOptions(info({}, false)).map((o) => o.value)).toEqual(['auto', 'cpu']);
	});

	it('keeps a saved GPU choice the host can no longer run', () => {
		const saved = info({ value: 'nvidia', effective: null, error: 'no GPU' }, false);
		expect(processorOptions(saved).map((o) => o.value)).toEqual(['auto', 'nvidia', 'cpu']);
	});
});

describe('processorNotes', () => {
	it('says what Automatic gives here', () => {
		expect(processorNotes(info())).toEqual([
			{ text: 'In use: NVIDIA GPU (GeForce RTX 3070)', bad: false }
		]);
	});

	it('says nothing more for an explicit choice the host runs', () => {
		expect(processorNotes(info({ value: 'cpu', effective: 'CPU' }))).toEqual([]);
	});

	it('says no GPU was found once', () => {
		expect(processorNotes(info({}, false))).toEqual([
			{ text: 'In use: CPU', bad: false },
			{ text: 'NVIDIA GPU: None found', bad: false }
		]);
	});

	it('gives the reason a chosen GPU cannot be used, in the error tone', () => {
		const saved = info(
			{ value: 'nvidia', effective: null, error: 'no NVIDIA GPU visible (NVML found none)' },
			false
		);
		expect(processorNotes(saved)).toEqual([
			{ text: 'Not usable: no NVIDIA GPU visible (NVML found none)', bad: true }
		]);
	});

	it('claims nothing before the worker reported', () => {
		const unreported = info({ reported: false, effective: null, checked_at: null }, false);
		expect(processorNotes(unreported)).toEqual([
			{ text: 'In use: Unknown until the worker starts', bad: false }
		]);
	});
});
