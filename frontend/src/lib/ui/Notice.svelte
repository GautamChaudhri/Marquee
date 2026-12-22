<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';

	/** An empty, loading, or failed state, in words, with an optional action. `onRetry` adds
	 *  the usual "Try again"; `action` takes any other. `plain` has no border or fill, for use
	 *  inside a card, which already has both. */
	let {
		tone = 'info',
		message,
		plain = false,
		testid,
		onRetry,
		action
	}: {
		tone?: 'info' | 'bad' | 'loading';
		message: string;
		plain?: boolean;
		testid?: string;
		onRetry?: () => void;
		action?: Snippet;
	} = $props();
</script>

<div
	class="notice {tone}"
	class:plain
	role={tone === 'bad' ? 'alert' : 'status'}
	data-testid={testid}
>
	<span>{message}</span>
	{#if onRetry}<Button size="sm" onclick={onRetry}>Try again</Button>{/if}
	{#if action}{@render action()}{/if}
</div>

<style>
	.notice {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-8) 14px;
		padding: var(--space-12) 14px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line);
		background: var(--panel);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	.bad {
		border-color: color-mix(in srgb, var(--bad) var(--tone-border), transparent);
		background: color-mix(in srgb, var(--bad) var(--tone-fill), var(--panel));
		color: var(--bad);
	}
	.plain {
		padding: var(--space-8) 0;
		border: 0;
		border-radius: 0;
		background: none;
	}
	.loading span {
		animation: mq-pulse 1.4s ease-in-out infinite;
	}
</style>
