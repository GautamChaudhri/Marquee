<script lang="ts">
	import StatusDot from './StatusDot.svelte';

	/** A state: a dot and a word in one tone. Green is healthy or ready, blue in progress,
	 *  amber needs attention, red failed, grey none of these. `pill` puts it on a toned
	 *  surface, for the one state a page is about; `live` lets its dot pulse while something
	 *  goes on. */
	let {
		tone,
		label,
		pill = false,
		live = false,
		title,
		testid
	}: {
		tone: 'good' | 'info' | 'warn' | 'bad' | 'muted';
		label: string;
		pill?: boolean;
		live?: boolean;
		title?: string;
		testid?: string;
	} = $props();
</script>

<span class="status {tone}" class:pill class:live {title} data-testid={testid}
	><StatusDot inline quiet {label} {tone} />{label}</span
>

<style>
	.status {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		color: var(--words);
		font-size: var(--fs-control);
		font-weight: 600;
		white-space: nowrap;
	}
	.good {
		--tone: var(--good);
		--words: var(--good);
	}
	.info {
		--tone: var(--info);
		--words: var(--info);
	}
	.warn {
		--tone: var(--warn);
		--words: var(--warn-copy);
	}
	.bad {
		--tone: var(--bad);
		--words: var(--bad);
	}
	.muted {
		--tone: var(--faint);
		--words: var(--muted);
	}
	@media (prefers-reduced-motion: no-preference) {
		.live > :global(.dot) {
			animation: pulse 2.4s ease-in-out infinite;
		}
	}
	@keyframes pulse {
		0%,
		100% {
			box-shadow: 0 0 0 0 color-mix(in srgb, var(--tone) 45%, transparent);
		}
		50% {
			box-shadow: 0 0 0 5px color-mix(in srgb, var(--tone) 0%, transparent);
		}
	}
	.pill {
		min-height: var(--control-h);
		padding: 0 14px 0 var(--space-12);
		border: 1px solid color-mix(in srgb, var(--tone) var(--tone-border), transparent);
		border-radius: var(--radius-pill);
		background: color-mix(in srgb, var(--tone) var(--tone-fill), var(--panel));
		font-size: var(--fs-body);
	}
</style>
