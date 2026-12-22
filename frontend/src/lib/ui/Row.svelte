<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAttributes } from 'svelte/elements';
	import { provideField } from './field-context.ts';

	/** One line of a card: a label, then a value or a control, then a switch or an action at
	 *  the right end (`end`). A row without an end has two columns, not an empty third. With
	 *  `for` the label belongs to the control of that id, and a TextField or a Select inside
	 *  takes the id, the note, and the error; `labelId` names the label for a group of its own
	 *  (a Segmented). On a narrow screen the parts stack; `compact` keeps a figure and its one
	 *  action beside the label there. */
	let {
		label,
		for: target,
		labelId,
		note = null,
		error = null,
		compact = false,
		testid,
		end,
		children,
		...rest
	}: Omit<HTMLAttributes<HTMLDivElement>, 'class'> & {
		label: string;
		for?: string;
		labelId?: string;
		note?: string | null;
		error?: string | null;
		compact?: boolean;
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

	provideField({
		get id() {
			return target ?? `${uid}-control`;
		},
		get describedby() {
			return describedby;
		},
		get invalid() {
			return !!error;
		}
	});
</script>

<div {...rest} class="row" class:ended={end !== undefined} class:compact data-testid={testid}>
	{#if target}
		<label class="label" for={target} id={labelId}>{label}</label>
	{:else}
		<span class="label" id={labelId}>{label}</span>
	{/if}
	<div class="value">
		{@render children?.()}
		{#if note}<p class="note" id="{base}-note">{note}</p>{/if}
		{#if error}<p class="error" id="{base}-error" role="alert">{error}</p>{/if}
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
	@media (max-width: 720px) {
		.row:not(.compact) {
			grid-template-columns: minmax(0, 1fr);
			padding: 10px 0;
		}
		.row:not(.compact) .end {
			justify-content: flex-start;
		}
		.value:empty {
			display: none;
		}
		.compact {
			grid-template-columns: minmax(0, 1fr) auto;
		}
		.compact.ended {
			grid-template-columns: minmax(0, 1fr) auto auto;
		}
	}
</style>
