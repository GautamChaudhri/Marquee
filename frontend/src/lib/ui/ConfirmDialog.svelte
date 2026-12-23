<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import Modal from './Modal.svelte';
	import ModalHead from './ModalHead.svelte';

	/** A question before something happens: a title, a sentence, Cancel, and one button that
	 *  carries the act. It opens over any other popup. `tone` is the act's own colour: `good`
	 *  for choosing a poster, `bad` for what deletes, overwrites, or takes away a protection,
	 *  gold for the rest. */
	let {
		open = false,
		title,
		message,
		confirmLabel = 'Confirm',
		cancelLabel = 'Cancel',
		tone = 'gold',
		busy = false,
		confirmDisabled = false,
		maxWidth = '440px',
		onConfirm,
		onCancel,
		children
	}: {
		open?: boolean;
		title: string;
		message?: string;
		confirmLabel?: string;
		cancelLabel?: string;
		tone?: 'gold' | 'good' | 'bad';
		busy?: boolean;
		confirmDisabled?: boolean;
		maxWidth?: string;
		onConfirm: () => void;
		onCancel: () => void;
		children?: Snippet;
	} = $props();

	const variant = $derived(({ gold: 'primary', good: 'good', bad: 'danger' } as const)[tone]);

	function cancel() {
		if (!busy) onCancel();
	}

	// Heard in the capture phase and marked as handled while open, busy or not, so a popup this
	// confirmation sits on (lib/ui/Modal.svelte) leaves its own Escape alone and stays open.
	// It cancels only when not busy.
	function onKey(e: KeyboardEvent) {
		if (!open || e.key !== 'Escape') return;
		e.preventDefault();
		cancel();
	}
</script>

<svelte:window onkeydowncapture={onKey} />

{#if open}
	<!-- A key pressed in here is this popup's own: nothing around it hears it. -->
	<div class="layer" role="presentation" onkeydown={(e) => e.stopPropagation()}>
		<Modal label={title} onClose={cancel} {maxWidth} above>
			{#snippet head()}<ModalHead label={title} closable={!busy} onClose={cancel} />{/snippet}
			<div class="content">
				{#if message}<p>{message}</p>{/if}
				{@render children?.()}
			</div>
			{#snippet foot()}
				<Button onclick={onCancel} disabled={busy}>{cancelLabel}</Button>
				<!-- Busy, it keeps its name: a reader hears the same button, and that it works. -->
				<Button {variant} {busy} disabled={confirmDisabled} onclick={onConfirm}
					>{confirmLabel}</Button
				>
			{/snippet}
		</Modal>
	</div>
{/if}

<style>
	.layer {
		display: contents;
	}
	.content {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
	}
	p {
		margin: 0;
		font-size: var(--fs-control);
		line-height: 1.5;
		color: var(--muted);
	}
</style>
