<script lang="ts">
	import { goto } from '$app/navigation';
	import { noTasteProfile } from '#lib/stores/tasteProfile.ts';
	import Button from '#lib/ui/Button.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';

	/** Shown in place of queuing a run while there is no taste profile: what is missing, and
	 *  the one way to the page that builds it. */
	function close() {
		noTasteProfile.set(false);
	}

	function toTaste() {
		close();
		void goto('/taste');
	}
</script>

{#if $noTasteProfile}
	<Modal label="No taste profile" onClose={close} maxWidth="440px" testid="no-profile-dialog">
		{#snippet head()}<ModalHead label="No taste profile" onClose={close} />{/snippet}
		{#snippet foot()}<Button variant="primary" onclick={toTaste}>Open Taste</Button>{/snippet}
		<p>Not queued. Build a taste profile first.</p>
	</Modal>
{/if}

<style>
	p {
		margin: 0;
		color: var(--muted);
		font-size: var(--fs-body);
	}
</style>
