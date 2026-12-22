<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';

	/** A checkbox with its label beside it. The box is a real checkbox, drawn in gold when it
	 *  is ticked. */
	let {
		checked = $bindable(false),
		label,
		testid,
		disabled = false,
		onchange,
		...rest
	}: Omit<HTMLInputAttributes, 'type' | 'checked' | 'class' | 'onchange' | 'disabled'> & {
		checked?: boolean;
		label: string;
		testid?: string;
		disabled?: boolean;
		/** Called with the new value after a press. */
		onchange?: (checked: boolean) => void;
	} = $props();
</script>

<label class="check" class:off={disabled}>
	<input
		{...rest}
		type="checkbox"
		bind:checked={
			() => checked,
			(next) => {
				checked = next;
				onchange?.(next);
			}
		}
		{disabled}
		data-testid={testid}
	/>
	{label}
</label>

<style>
	.check {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		min-height: var(--control-h);
		color: var(--muted);
		font-size: var(--fs-control);
		cursor: pointer;
	}
	.check:has(input:checked),
	.check:hover:not(.off) {
		color: var(--text);
	}
	input {
		flex: none;
		display: grid;
		place-items: center;
		width: 17px;
		height: 17px;
		margin: 0;
		border: 1px solid var(--line2);
		border-radius: var(--radius-check);
		background: var(--field-bg);
		appearance: none;
		cursor: inherit;
	}
	.check:hover:not(.off) input:not(:checked) {
		border-color: var(--faint);
	}
	input:checked {
		border-color: var(--selected-border);
		background: var(--selected-bg);
	}
	/* The tick: two sides of a small box, turned. */
	input:checked::after {
		content: '';
		width: 9px;
		height: 5px;
		border-bottom: 2px solid var(--selected-text);
		border-left: 2px solid var(--selected-text);
		transform: translateY(-1px) rotate(-45deg);
	}
	.off {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
</style>
