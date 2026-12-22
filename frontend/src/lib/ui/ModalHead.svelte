<script lang="ts">
	import Button from './Button.svelte';
	import InfoTip from './InfoTip.svelte';
	import LabelTerm from './LabelTerm.svelte';

	/** A popup's heading: the plain label with its term beneath, an optional count beside it,
	 *  an optional "i" that says what the popup measures, and the close button (`closable`
	 *  false while something runs that must not be left). */
	let {
		label,
		term = null,
		count = null,
		tip = null,
		closable = true,
		onClose
	}: {
		label: string;
		term?: string | null;
		count?: string | null;
		tip?: string | null;
		closable?: boolean;
		onClose: () => void;
	} = $props();
</script>

<header class="head">
	<LabelTerm {label} {term} as="h2" size="lg" />
	{#if count}<span class="count">{count}</span>{/if}
	{#if tip}<span class="tip"
			><InfoTip label="About {label}" text={tip} span testid="head-tip" /></span
		>{/if}
	<span class="close">
		<Button icon="x" look="bare" aria-label="Close" disabled={!closable} onclick={onClose} />
	</span>
</header>

<style>
	/* The title is centred on the close button; a term beneath it makes the head taller. */
	.head {
		position: relative;
		flex: none;
		display: flex;
		align-items: flex-start;
		gap: var(--space-12);
		padding: var(--space-16) var(--space-16) var(--space-12) var(--modal-pad);
		border-bottom: 1px solid var(--line);
	}
	.head > :global(.pair) {
		padding-top: 5px;
	}
	.count {
		padding-top: var(--space-6);
		color: var(--muted);
		font-size: var(--fs-body);
		font-variant-numeric: tabular-nums;
	}
	.tip {
		padding-top: 7px;
	}
	.close {
		margin-left: auto;
	}
</style>
