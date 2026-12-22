<script lang="ts">
	/** The foot of a setup step: Back on the left; on the right what the step still needs, and
	 *  the button that moves on. A step with a form of its own passes `type="submit"` and no
	 *  `onNext`. */
	import Button from '#lib/ui/Button.svelte';

	let {
		label,
		onNext,
		onBack,
		disabled = false,
		busy = false,
		note = null,
		type = 'button',
		size = 'md',
		testid = 'setup-next'
	}: {
		label: string;
		onNext?: () => void;
		onBack?: (() => void) | null;
		disabled?: boolean;
		busy?: boolean;
		/** "Missing: TMDB connection" beside the button while it is disabled. */
		note?: string | null;
		type?: 'button' | 'submit';
		/** `lg` under the account form, whose fields are that size, as at sign-in. */
		size?: 'md' | 'lg';
		testid?: string;
	} = $props();
</script>

<div class="foot">
	{#if onBack}
		<Button onclick={onBack} data-testid="setup-back">Back</Button>
	{/if}
	<span class="end">
		{#if note}<span class="note" data-testid="setup-note">{note}</span>{/if}
		<Button variant="primary" {type} {size} {disabled} {busy} onclick={onNext} data-testid={testid}
			>{label}</Button
		>
	</span>
</div>

<style>
	.foot {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-8) var(--space-12);
		padding-top: var(--space-16);
		border-top: 1px solid var(--line);
	}
	.end {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: var(--space-8) var(--space-12);
	}
	.note {
		color: var(--muted);
		font-size: var(--fs-control);
	}
</style>
