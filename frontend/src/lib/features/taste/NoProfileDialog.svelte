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
		<ModalHead label="No taste profile" onClose={close} />
		<div class="body">
			<p>A run ranks posters by the taste profile, and none exists. No run was queued.</p>
			<div class="foot">
				<Button variant="primary" onclick={toTaste}>Go to Taste</Button>
			</div>
		</div>
	</Modal>
{/if}

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: 20px 22px 22px;
	}
	p {
		margin: 0;
		color: var(--muted);
		font-size: 13.5px;
		line-height: 1.5;
	}
	.foot {
		display: flex;
		justify-content: flex-end;
	}
</style>
