<script lang="ts">
	import Icon from './Icon.svelte';
	import LabelTerm from './LabelTerm.svelte';

	/** A popup's heading: the plain label with its term beneath, an optional count beside it,
	 *  and the close button. */
	let {
		label,
		term = null,
		count = null,
		onClose
	}: { label: string; term?: string | null; count?: string | null; onClose: () => void } = $props();
</script>

<header class="head">
	<LabelTerm {label} {term} as="h2" size="lg" />
	{#if count}<span class="count">{count}</span>{/if}
	<button class="close" type="button" onclick={onClose} aria-label="Close">
		<Icon name="x" size={18} />
	</button>
</header>

<style>
	.head {
		flex: none;
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 18px 22px 16px;
		border-bottom: 1px solid var(--line);
	}
	.count {
		color: var(--muted);
		font-size: 14px;
		padding-top: 1px;
		font-variant-numeric: tabular-nums;
	}
	.close {
		margin-left: auto;
		display: grid;
		place-items: center;
		width: 32px;
		height: 32px;
		padding: 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--muted);
	}
	.close:hover {
		background: var(--panel2);
		color: var(--text);
	}
</style>
