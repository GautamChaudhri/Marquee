<script lang="ts" generics="T extends string">
	/** One choice of a few, side by side in one outline, the chosen one lit. A radio group:
	 *  Tab reaches the chosen option, the arrow keys move between them. `small` is the compact
	 *  size a table row uses. */
	let {
		name,
		options,
		value = $bindable(),
		label = undefined,
		labelledby = undefined,
		small = false,
		testid = undefined,
		onchange = undefined
	}: {
		name: string;
		options: readonly { value: T; label: string }[];
		value: T;
		label?: string;
		labelledby?: string;
		small?: boolean;
		testid?: string;
		onchange?: (value: T) => void;
	} = $props();
</script>

<span
	class="seg"
	class:small
	role="radiogroup"
	aria-label={label}
	aria-labelledby={labelledby}
	data-testid={testid}
>
	{#each options as option (option.value)}
		<label class:on={value === option.value}>
			<input
				type="radio"
				{name}
				value={option.value}
				checked={value === option.value}
				onchange={() => {
					value = option.value;
					onchange?.(option.value);
				}}
				data-testid={testid ? `${testid}-${option.value}` : undefined}
			/>
			{option.label}
		</label>
	{/each}
</span>

<style>
	.seg {
		display: inline-flex;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		overflow: hidden;
	}
	.seg label {
		position: relative;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-height: 32px;
		padding: 0 14px;
		color: var(--muted);
		font-size: 13px;
		white-space: nowrap;
		cursor: pointer;
	}
	.seg.small label {
		min-height: 28px;
		padding: 0 9px;
		font-size: 12.5px;
	}
	.seg label + label {
		border-left: 1px solid var(--line2);
	}
	.seg label:hover {
		color: var(--text);
	}
	.seg label.on {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.seg input {
		position: absolute;
		opacity: 0;
		inset: 0;
		margin: 0;
		cursor: pointer;
	}
	.seg label:has(input:focus-visible) {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
</style>
