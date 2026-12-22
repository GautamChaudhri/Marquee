/** How a label hands its control what it needs. Field.svelte and Row.svelte give an id (the
 *  label's `for`), the ids of the note and the error, and whether the value is refused;
 *  TextField.svelte and Select.svelte take them unless their own props say otherwise. */
import { getContext, setContext } from 'svelte';

const KEY = Symbol('field');

export interface FieldContext {
	readonly id: string;
	/** Ids of the note and the error that are shown now, for `aria-describedby`. */
	readonly describedby: string | undefined;
	readonly invalid: boolean;
}

export function provideField(field: FieldContext): void {
	setContext(KEY, field);
}

export function useField(): FieldContext | undefined {
	return getContext<FieldContext | undefined>(KEY);
}
