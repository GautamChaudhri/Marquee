<script lang="ts">
	import { dismiss, toasts } from '#lib/stores/toast.ts';
	import Button from './Button.svelte';
</script>

<div class="toasts" aria-live="polite" role="status">
	{#each $toasts as item (item.id)}
		<div class="toast mq-rise {item.tone}">
			<span>{item.message}</span>
			<Button
				icon="x"
				look="bare"
				size="sm"
				aria-label="Close message"
				onclick={() => dismiss(item.id)}
			/>
		</div>
	{/each}
</div>

<style>
	.toasts {
		position: fixed;
		right: 16px;
		bottom: 16px;
		left: 16px;
		z-index: var(--z-toast);
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		gap: var(--space-8);
		pointer-events: none;
	}
	.toast {
		pointer-events: auto;
		max-width: 420px;
		display: flex;
		align-items: center;
		gap: var(--space-8);
		padding: var(--space-6) var(--space-6) var(--space-6) 14px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--panel);
		box-shadow: var(--shadow-pop);
		font-size: var(--fs-control);
	}
	.toast.good {
		border-color: color-mix(in srgb, var(--good) var(--tone-border), transparent);
		background: color-mix(in srgb, var(--good) var(--tone-fill), var(--panel));
	}
	.toast.bad {
		border-color: color-mix(in srgb, var(--bad) var(--tone-border), transparent);
		background: color-mix(in srgb, var(--bad) var(--tone-fill), var(--panel));
		color: var(--bad);
	}
</style>
