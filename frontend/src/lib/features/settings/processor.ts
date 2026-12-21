/** What the Engine tab's Processor row shows, decided without the browser: the choices it
 *  offers and the notes beside them. */
import type { ProcessorInfo, ProcessorValue } from '#lib/api/types.ts';

export interface ProcessorNote {
	text: string;
	bad: boolean;
}

/** The choices this host can run, by the worker's last report. A saved choice the host can
 *  no longer run stays listed, so the row shows what is saved. */
export function processorOptions(info: ProcessorInfo): { value: ProcessorValue; label: string }[] {
	return info.choices
		.filter((choice) => choice.available || choice.value === info.value)
		.map(({ value, label }) => ({ value, label }));
}

/** The notes beside the choice, each fact once: what Automatic gives here, why the chosen
 *  processor cannot be used, and that no GPU was found (the GPU choice is then absent). */
export function processorNotes(info: ProcessorInfo): ProcessorNote[] {
	if (!info.reported) return [{ text: 'In use: Unknown until the worker starts', bad: false }];
	if (info.error) return [{ text: `Not usable: ${info.error}`, bad: true }];
	const notes: ProcessorNote[] = [];
	if (info.value === 'auto' && info.effective)
		notes.push({ text: `In use: ${info.effective}`, bad: false });
	if (!info.gpu_name) notes.push({ text: 'NVIDIA GPU: None found', bad: false });
	return notes;
}
