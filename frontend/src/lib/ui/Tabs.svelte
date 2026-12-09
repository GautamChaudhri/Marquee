<script lang="ts" generics="K extends string">
	/** A row of tabs: real tabs for assistive technology (a tablist of tab buttons, each
	 *  naming the panel it controls), moved through with the arrow keys, Home, and End. The
	 *  page renders the panels with `role="tabpanel"`, `id` `<idPrefix>-panel-<key>`, and
	 *  `aria-labelledby` `<idPrefix>-tab-<key>`. */
	let {
		tabs,
		active,
		label,
		idPrefix,
		onChange
	}: {
		tabs: { key: K; label: string; count?: number }[];
		active: K;
		label: string;
		idPrefix: string;
		onChange: (key: K) => void;
	} = $props();

	let list = $state<HTMLDivElement | null>(null);

	function keydown(event: KeyboardEvent, index: number) {
		const last = tabs.length - 1;
		const next =
			event.key === 'ArrowRight'
				? (index + 1) % tabs.length
				: event.key === 'ArrowLeft'
					? (index - 1 + tabs.length) % tabs.length
					: event.key === 'Home'
						? 0
						: event.key === 'End'
							? last
							: null;
		if (next === null) return;
		event.preventDefault();
		const tab = tabs[next]!;
		onChange(tab.key);
		list?.querySelector<HTMLButtonElement>(`#${idPrefix}-tab-${tab.key}`)?.focus();
	}
</script>

<div class="tabs" role="tablist" aria-label={label} bind:this={list}>
	{#each tabs as tab, i (tab.key)}
		{@const on = tab.key === active}
		<button
			type="button"
			role="tab"
			id="{idPrefix}-tab-{tab.key}"
			aria-selected={on}
			aria-controls="{idPrefix}-panel-{tab.key}"
			tabindex={on ? 0 : -1}
			class:on
			onclick={() => onChange(tab.key)}
			onkeydown={(e) => keydown(e, i)}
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
		gap: 6px;
	}
	button {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		padding: 7px 14px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--line2);
		background: var(--panel);
		color: var(--muted);
		font-size: 13px;
		font-weight: 600;
		cursor: pointer;
	}
	button:hover {
		color: var(--text);
	}
	button.on {
		border-color: var(--gold-deep);
		background: var(--gold-soft);
		color: var(--text);
	}
	button:focus-visible {
		outline: 2px solid var(--text);
		outline-offset: 2px;
	}
	.count {
		min-width: 20px;
		padding: 1px 6px;
		border-radius: var(--radius-pill);
		background: var(--panel2);
		color: var(--muted);
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
		text-align: center;
	}
	button.on .count {
		background: var(--gold);
		color: var(--on-gold);
	}
</style>
