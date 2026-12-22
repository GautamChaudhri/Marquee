<script lang="ts">
	/** An on/off switch: a button with the `switch` role, its label beside it. */
	let {
		checked = $bindable(false),
		label,
		testid,
		disabled = false,
		onchange
	}: {
		checked?: boolean;
		label: string;
		testid?: string;
		disabled?: boolean;
		/** Called with the new value after a press. */
		onchange?: (checked: boolean) => void;
	} = $props();
</script>

<button
	type="button"
	role="switch"
	class="switch"
	class:on={checked}
	aria-checked={checked}
	data-testid={testid}
	{disabled}
	onclick={() => {
		checked = !checked;
		onchange?.(checked);
	}}
>
	<span class="track" aria-hidden="true"><span class="knob"></span></span>
	<span class="label">{label}</span>
</button>

<style>
	.switch {
		display: inline-flex;
		align-items: center;
		gap: 9px;
		min-height: var(--control-h);
		padding: 0;
		border: 0;
		border-radius: var(--radius-pill);
		background: none;
		color: var(--muted);
		font-size: var(--fs-control);
		cursor: pointer;
	}
	.switch.on,
	.switch:hover:not(:disabled) {
		color: var(--text);
	}
	.track {
		position: relative;
		flex: none;
		width: 34px;
		height: 20px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel2);
		transition: background 0.15s ease;
	}
	.switch:hover:not(:disabled):not(.on) .track {
		border-color: var(--faint);
	}
	.knob {
		position: absolute;
		top: 2px;
		left: 2px;
		width: 14px;
		height: 14px;
		border-radius: var(--radius-pill);
		background: var(--muted);
		transition: transform 0.15s ease;
	}
	.on .track {
		border-color: var(--selected-border);
		background: var(--selected-bg);
	}
	.on .knob {
		background: var(--selected-text);
		transform: translateX(14px);
	}
	.switch:disabled {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
	@media (prefers-reduced-motion: reduce) {
		.track,
		.knob {
			transition: none;
		}
	}
</style>
