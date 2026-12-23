<script lang="ts" generics="T extends string">
	import Icon from './Icon.svelte';

	/** One choice of a few, side by side in one pill frame, the chosen one in solid gold. It is
	 *  a radio group: Tab reaches the chosen option, the arrow keys move between them. With
	 *  `buttons` it is a group of toggle buttons instead (`aria-pressed`), for switching how a
	 *  page is shown rather than filling in a form. An option may have an icon and a count.
	 *  `small` is the size a table row uses; `stack` sets long options under one another on a
	 *  narrow screen. */
	let {
		name = undefined,
		options,
		value = $bindable(),
		label = undefined,
		labelledby = undefined,
		small = false,
		buttons = false,
		stack = false,
		disabled = false,
		testid = undefined,
		onchange = undefined
	}: {
		/** The radio group's name; a group of buttons needs none. */
		name?: string;
		options: readonly {
			value: T;
			label: string;
			icon?: string;
			count?: number;
			disabled?: boolean;
		}[];
		value: T;
		label?: string;
		labelledby?: string;
		small?: boolean;
		buttons?: boolean;
		stack?: boolean;
		disabled?: boolean;
		testid?: string;
		onchange?: (value: T) => void;
	} = $props();

	const uid = $props.id();

	function choose(next: T) {
		value = next;
		onchange?.(next);
	}
</script>

{#snippet words(option: (typeof options)[number])}
	{#if option.icon}<Icon name={option.icon} size={14} />{/if}
	{option.label}
	{#if option.count !== undefined}<span class="n">{option.count}</span>{/if}
{/snippet}

<span
	class="seg"
	class:small
	class:stack
	role={buttons ? 'group' : 'radiogroup'}
	aria-label={label}
	aria-labelledby={labelledby}
	data-testid={testid}
>
	{#each options as option (option.value)}
		{@const on = value === option.value}
		{@const off = disabled || option.disabled}
		{@const id = testid ? `${testid}-${option.value}` : undefined}
		{#if buttons}
			<button
				type="button"
				class="option"
				class:on
				class:off
				aria-pressed={on}
				disabled={off}
				onclick={() => choose(option.value)}
				data-testid={id}>{@render words(option)}</button
			>
		{:else}
			<label class="option" class:on class:off>
				<input
					type="radio"
					name={name ?? uid}
					value={option.value}
					checked={on}
					disabled={off}
					onchange={() => choose(option.value)}
					data-testid={id}
				/>
				{@render words(option)}
			</label>
		{/if}
	{/each}
</span>

<style>
	/* The frame's height is the control's: 1 px of border and 3 px of padding on each side
	   leave the option 24 px, or 20 in the small size. */
	.seg {
		--frame: 8px;
		display: inline-flex;
		gap: var(--space-2);
		max-width: 100%;
		padding: 3px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: var(--field-bg);
	}
	.option {
		position: relative;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-6);
		min-height: calc(var(--control-h) - var(--frame));
		padding: 0 var(--space-12);
		border: 1px solid transparent;
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font: inherit;
		font-size: var(--fs-control);
		font-weight: 500;
		line-height: 1.3;
		white-space: nowrap;
		cursor: pointer;
	}
	.small .option {
		min-height: calc(var(--control-h-sm) - var(--frame));
		padding: 0 9px;
	}
	.option:hover:not(.off) {
		color: var(--text);
	}
	.option.on,
	.option.on:hover:not(.off) {
		border-color: var(--selected-border);
		background: var(--selected-bg);
		color: var(--selected-text);
	}
	.option.off {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
	.n {
		font-variant-numeric: tabular-nums;
	}
	input {
		position: absolute;
		opacity: 0;
		inset: 0;
		margin: 0;
		cursor: inherit;
	}
	/* The focused option is over its neighbours, so they do not cut the ring. A radio is not
	   drawn itself, so its option carries the ring for it. */
	.option:focus-visible,
	.option:has(input:focus-visible) {
		z-index: var(--z-raised);
	}
	.option:has(input:focus-visible) {
		outline: 2px solid var(--focus-ring);
		outline-offset: 2px;
	}
	/* Where a row's parts stack (Row.svelte). */
	:global([data-rows='stacked']) .stack {
		display: flex;
		flex-direction: column;
		border-radius: var(--radius);
	}
	:global([data-rows='stacked']) .stack .option {
		justify-content: flex-start;
	}
</style>
