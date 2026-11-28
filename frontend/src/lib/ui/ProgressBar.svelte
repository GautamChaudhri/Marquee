<script lang="ts">
	/** A thin bar for how far along something is, from 0 to 1 (a value past 1 is full).
	 *  `label` names it for a screen reader; any visible words belong beside it. */
	let { value, label }: { value: number; label: string } = $props();

	const share = $derived(Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0)));
</script>

<div
	class="track"
	role="progressbar"
	aria-label={label}
	aria-valuemin="0"
	aria-valuemax="100"
	aria-valuenow={Math.round(share * 100)}
>
	<div class="fill" style:width="{share * 100}%"></div>
</div>

<style>
	.track {
		height: 4px;
		border-radius: var(--radius-pill);
		background: var(--line);
		overflow: hidden;
	}
	.fill {
		height: 100%;
		border-radius: inherit;
		background: var(--gold);
	}
</style>
