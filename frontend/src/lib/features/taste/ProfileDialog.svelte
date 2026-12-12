<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	/** The taste profile's internals, as one list: which one is in use, when and how it was
	 *  built, what it holds, and the revision of the posters it learns from. */
	let { status, onClose }: { status: TasteStatus; onClose: () => void } = $props();

	const SOURCES: Record<string, string> = {
		seed: 'Library posters',
		rebuild: 'Rebuild'
	};
</script>

<Modal label="Taste profile" {onClose} maxWidth="520px" testid="profile-dialog">
	<ModalHead label="Taste profile" term="profile" {onClose} />
	<div class="body" data-testid="profile">
		{#if status.profile}
			<dl>
				<dt>Profile</dt>
				<dd>{status.profile.id}</dd>
				<dt>Built</dt>
				<dd>{formatWhen(status.profile.created_at)}</dd>
				<dt>Source</dt>
				<dd>{SOURCES[status.profile.source] ?? status.profile.source}</dd>
				<dt>Posters</dt>
				<dd>
					{status.profile.positives} liked{#if status.profile.negatives > 0}
						· {status.profile.negatives} disliked{/if}
				</dd>
				<dt>Hash</dt>
				<dd><code title={status.profile.sha256}>{status.profile.sha256.slice(0, 12)}</code></dd>
				<dt>Revision</dt>
				<dd><code title={status.revision}>{status.revision.slice(0, 12)}</code></dd>
			</dl>
		{:else}
			<Notice message="No taste profile" />
		{/if}
	</div>
</Modal>

<style>
	.body {
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	dl {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 12px 28px;
		margin: 0;
	}
	dt {
		color: var(--muted);
	}
	dd {
		margin: 0;
	}
	code {
		font-family: var(--font-mono);
		font-size: 12.5px;
	}
</style>
