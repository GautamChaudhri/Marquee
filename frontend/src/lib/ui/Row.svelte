<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAttributes } from 'svelte/elements';
	import { provideField } from './field-context.svelte.ts';

	/** One line of a card: a label, then a value or a control, then a switch or an action at
	 *  the right end (`end`). A row without an end has two columns, not an empty third. A
	 *  TextField, a Select, or a Switch inside is named by the label and takes the note and the
	 *  error; a second one needs a name of its own (`aria-label`). `for` gives the first one an id, or
	 *  points the label at another control of that id; `labelId` names the label for a group of
	 *  its own (a Segmented). The parts stack where a card is narrow: on a phone, and
	 *  beside the navigation on a small tablet; `compact` keeps a figure and its one
	 *  action beside the label there. */
	let {
		label,
		for: target,
		labelId,
		note = null,
		noteTestid,
		error = null,
		errorTestid,
		compact = false,
		top = false,
		testid,
		end,
		children,
		...rest
	}: Omit<HTMLAttributes<HTMLDivElement>, 'class'> & {
		label: string;
		for?: string;
		labelId?: string;
		/** Words, or a snippet for a note with more in it than words. */
		note?: string | Snippet | null;
		noteTestid?: string;
		error?: string | Snippet | null;
		errorTestid?: string;
		compact?: boolean;
		/** The label beside the first line of a tall value, not beside its middle. */
		top?: boolean;
		testid?: string;
		end?: Snippet;
		children?: Snippet;
	} = $props();

	const uid = $props.id();
	const base = $derived(target ?? uid);
	const describedby = $derived(
		[note ? `${base}-note` : null, error ? `${base}-error` : null].filter(Boolean).join(' ') ||
			undefined
	);

	const field = provideField({
		get id() {
			return target ?? `${uid}-control`;
		},
		get labelId() {
			return labelId ?? `${base}-label`;
		},
		get describedby() {
			return describedby;
		},
		get invalid() {
			return !!error;
		}
	});
	const labels = $derived(field.target ?? target);
	/** Nothing between the label and the end. */
	const bare = $derived(!children && !note && !error);
</script>

<div
	{...rest}
	class="row"
	class:ended={end !== undefined}
	class:compact
	class:top
	class:bare
	data-testid={testid}
>
	{#if labels}
		<label class="label" for={labels} id={labelId ?? `${base}-label`}>{label}</label>
	{:else}
		<span class="label" id={labelId ?? `${base}-label`}>{label}</span>
	{/if}
	<div class="value">
		{@render children?.()}
		{#if note}
			<p class="note" id="{base}-note" data-testid={noteTestid}>
				{#if typeof note === 'function'}{@render note()}{:else}{note}{/if}
			</p>
		{/if}
		{#if error}
			<p class="error" id="{base}-error" role="alert" data-testid={errorTestid}>
				{#if typeof error === 'function'}{@render error()}{:else}{error}{/if}
			</p>
		{/if}
	</div>
	{#if end}<div class="end">{@render end()}</div>{/if}
</div>

<style>
	.row {
		display: grid;
		grid-template-columns: minmax(120px, 170px) minmax(0, 1fr);
		align-items: center;
		gap: var(--space-6) var(--space-16);
		min-height: var(--row-h);
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
		font-size: var(--fs-control);
	}
	.row:first-child {
		border-top: 0;
	}
	.ended {
		grid-template-columns: minmax(120px, 170px) minmax(0, 1fr) auto;
	}
	.top {
		align-items: start;
	}
	.label {
		color: var(--muted);
	}
	.value {
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.end {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-8);
	}
	p {
		margin: 0;
		font-size: var(--fs-note);
	}
	/* Under a control the line needs air; alone in the row it is the value. */
	p:not(:first-child) {
		margin-top: var(--space-6);
	}
	.note {
		color: var(--faint);
	}
	.error {
		color: var(--bad);
	}
	/* The layout says when (routes/+layout.svelte): it knows if the navigation is beside. */
	:global([data-rows='stacked']) .row:not(.compact) {
		grid-template-columns: minmax(0, 1fr);
		padding: 10px 0;
	}
	:global([data-rows='stacked']) .row:not(.compact) .end {
		justify-content: flex-start;
	}
	:global([data-rows='stacked']) .bare .value {
		display: none;
	}
	:global([data-rows='stacked']) .compact {
		grid-template-columns: auto minmax(0, 1fr);
	}
	:global([data-rows='stacked']) .compact.ended {
		grid-template-columns: auto minmax(0, 1fr) auto;
	}
	:global([data-rows='stacked']) .compact .value {
		text-align: end;
	}
	/* No value: the end takes its column. */
	:global([data-rows='stacked']) .compact.bare .end {
		grid-column: 2 / -1;
	}
</style>
