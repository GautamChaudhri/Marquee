<script lang="ts">
	/** A text settings popup before what it shows is there: loading, or why it failed. */
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { POPUP_WIDTH } from './textProfiles.ts';

	let {
		label,
		error,
		onRetry,
		onClose
	}: { label: string; error: string | null; onRetry: () => void; onClose: () => void } = $props();
</script>

<Modal {label} maxWidth={POPUP_WIDTH} {onClose}>
	{#snippet head()}<ModalHead {label} {onClose} />{/snippet}
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" {onRetry} />
	{:else}
		<Notice tone="loading" message="Loading…" />
	{/if}
</Modal>
