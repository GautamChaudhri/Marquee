<script lang="ts" generics="K extends string">
	/** A row of tabs: real tabs for assistive technology (a tablist of tab buttons, each
	 *  naming the panel it controls), moved through with the arrow keys, Home, and End. The
	 *  `count` sits after a tab's label; a `disabled` tab is passed over by the arrow keys. The
	 *  page renders the panels with `role="tabpanel"`, `id` `<idPrefix>-panel-<key>`, and
	 *  `aria-labelledby` `<idPrefix>-tab-<key>`. */
	let {
		tabs,
		active,
		label,
		idPrefix,
		onChange
	}: {
		tabs: { key: K; label: string; count?: number; disabled?: boolean }[];
		active: K;
		label: string;
		idPrefix: string;
		onChange: (key: K) => void;
	} = $props();

	let list = $state<HTMLDivElement | null>(null);
	/** The tab that Tab reaches: the open one, or the first that can be used while the open
	 *  one cannot. */
	const stop = $derived(
		(tabs.find((tab) => tab.key === active && !tab.disabled) ?? tabs.find((tab) => !tab.disabled))
			?.key
	);

	function keydown(event: KeyboardEvent, key: K) {
		const open = tabs.filter((tab) => !tab.disabled);
		const at = open.findIndex((tab) => tab.key === key);
		const last = open.length - 1;
		const next =
			event.key === 'ArrowRight'
				? (at + 1) % open.length
				: event.key === 'ArrowLeft'
					? (at - 1 + open.length) % open.length
					: event.key === 'Home'
						? 0
						: event.key === 'End'
							? last
							: null;
		if (next === null) return;
		event.preventDefault();
		const tab = open[next]!;
		onChange(tab.key);
		list?.querySelector<HTMLButtonElement>(`#${idPrefix}-tab-${tab.key}`)?.focus();
	}
</script>

<div class="tabs" role="tablist" aria-label={label} bind:this={list}>
	{#each tabs as tab (tab.key)}
		{@const on = tab.key === active}
		<button
			type="button"
			role="tab"
			id="{idPrefix}-tab-{tab.key}"
			aria-selected={on}
			aria-controls="{idPrefix}-panel-{tab.key}"
			tabindex={tab.key === stop ? 0 : -1}
			class:on
			disabled={tab.disabled}
			onclick={() => onChange(tab.key)}
			onkeydown={(e) => keydown(e, tab.key)}
		>
			{tab.label}
			{#if tab.count !== undefined}<span class="count">{tab.count}</span>{/if}
		</button>
	{/each}
</div>

<style>
	.tabs {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
	}
	button {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		min-height: var(--control-h);
		padding: 0 14px;
		border-radius: var(--radius-pill);
		border: 1px solid transparent;
		background: none;
		color: var(--muted);
		font-size: var(--fs-control);
		font-weight: 600;
		white-space: nowrap;
		cursor: pointer;
	}
	button:hover:not(:disabled) {
		background: var(--panel2);
		color: var(--text);
	}
	button.on,
	button.on:hover:not(:disabled) {
		border-color: var(--selected-border);
		background: var(--selected-bg);
		color: var(--selected-text);
	}
	button:disabled {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}
	/* Tinted from the tab's own text, so it belongs to the tab in either state. */
	.count {
		min-width: 20px;
		padding: 1px var(--space-6);
		border-radius: var(--radius-pill);
		background: color-mix(in srgb, currentColor var(--count-fill), transparent);
		box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor var(--count-ring), transparent);
		font-size: var(--fs-label);
		font-variant-numeric: tabular-nums;
		text-align: center;
	}
</style>
