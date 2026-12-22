/** How a label and its control find each other. Field.svelte and Row.svelte offer an id, the
 *  ids of the note and the error, and whether the value is refused; TextField.svelte and
 *  Select.svelte take part with `useControl`, Switch.svelte with `useSwitch`, and spread what it
 *  answers.
 *
 *  An id belongs to one element, so only the first control inside takes the one offered, and
 *  the label points at it. A control after it is named by the label's text unless it has a
 *  name of its own, which it should have: two controls under one name are told apart by eye
 *  only. */
import { getContext, onDestroy, setContext } from 'svelte';
import type { AriaAttributes } from 'svelte/elements';

const KEY = Symbol('field');

/** What a Field or a Row offers. */
export interface FieldOffer {
	/** The id for the first control. */
	readonly id: string;
	readonly labelId: string;
	/** Ids of the note and the error that are shown now, for `aria-describedby`. */
	readonly describedby: string | undefined;
	readonly invalid: boolean;
}

/** What a control was given by whoever uses it. */
export interface OwnAttributes {
	id?: string | null;
	invalid?: boolean;
	'aria-label'?: string | null;
	'aria-labelledby'?: string | null;
	'aria-describedby'?: string | null;
	'aria-invalid'?: AriaAttributes['aria-invalid'];
}

interface Control {
	/** What the label points at; none for a control the label names without pressing it. */
	readonly id: string | undefined;
}

interface Context {
	readonly offer: FieldOffer;
	/** The control the label belongs to. */
	readonly first: Control | undefined;
	join(control: Control): void;
	leave(control: Control): void;
}

/** Offer an id and a name to the controls inside. `target` is the id the label must point at:
 *  the first control's, or undefined while there is none. */
export function provideField(offer: FieldOffer): { readonly target: string | undefined } {
	// The list is plain on purpose: a control leaves while it is torn down, when Svelte still
	// answers a read of changed state with its old value. Only the first one is watched.
	const inside: Control[] = [];
	let first = $state.raw<Control>();
	setContext<Context>(KEY, {
		offer,
		get first() {
			return first;
		},
		join(control) {
			inside.push(control);
			first = inside[0];
		},
		leave(control) {
			inside.splice(inside.indexOf(control), 1);
			first = inside[0];
		}
	});
	return {
		get target() {
			return first?.id;
		}
	};
}

const joined = (...ids: (string | null | undefined)[]) =>
	ids.filter(Boolean).join(' ') || undefined;

/** The attributes of a Switch, which has words of its own beside it. The first control in a
 *  Field or a Row takes the label's name and the note; one after another control keeps its own
 *  words as its name. It takes no id, so the label stays plain words: a press on it, far from
 *  the switch, must not change a setting. */
export function useSwitch() {
	const field = getContext<Context | undefined>(KEY);
	const control: Control = { id: undefined };
	if (field) {
		field.join(control);
		onDestroy(() => field.leave(control));
	}
	return {
		get attributes() {
			if (field?.first !== control) return {};
			return {
				'aria-labelledby': field.offer.labelId,
				'aria-describedby': field.offer.describedby
			};
		}
	};
}

/** The attributes of a control, from its own props and from the Field or Row around it, if
 *  there is one. A caller's description is added to the field's; anything else of a caller's
 *  wins. */
export function useControl(own: () => OwnAttributes) {
	const field = getContext<Context | undefined>(KEY);
	const control: Control = {
		get id() {
			return id;
		}
	};
	const first = $derived(field?.first === control);
	const id = $derived(own().id ?? (first ? field?.offer.id : undefined));
	if (field) {
		field.join(control);
		onDestroy(() => field.leave(control));
	}
	const named = $derived(!!(own()['aria-label'] || own()['aria-labelledby']));
	const refused = $derived.by(() => {
		const { invalid, 'aria-invalid': aria } = own();
		if (invalid !== undefined) return invalid;
		if (aria !== undefined && aria !== null) return aria !== false && aria !== 'false';
		return field?.offer.invalid ?? false;
	});
	return {
		get attributes() {
			return {
				id,
				'aria-labelledby':
					own()['aria-labelledby'] ?? (field && !first && !named ? field.offer.labelId : undefined),
				'aria-describedby': joined(field?.offer.describedby, own()['aria-describedby']),
				'aria-invalid': refused || undefined
			};
		}
	};
}
