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
		padding: 2px 0;
		border: 0;
		background: none;
		color: var(--muted);
		font-size: 12.5px;
		cursor: pointer;
	}
	.switch:hover,
	.switch.on {
		color: var(--text);
	}
	.track {
		position: relative;
		flex: none;
		width: 30px;
		height: 17px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel2);
		transition: background 0.15s ease;
	}
	.knob {
		position: absolute;
		top: 2px;
		left: 2px;
		width: 11px;
		height: 11px;
		border-radius: var(--radius-pill);
		background: var(--muted);
		transition: transform 0.15s ease;
	}
	.on .track {
		border-color: var(--gold-deep);
		background: var(--gold);
	}
	.on .knob {
		background: var(--on-gold);
		transform: translateX(13px);
	}
	.switch:focus-visible {
		outline: 2px solid var(--text);
		outline-offset: 3px;
		border-radius: var(--radius-sm);
	}
	@media (prefers-reduced-motion: reduce) {
		.track,
		.knob {
			transition: none;
		}
	}
</style>
