<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { exemplarCounts } from './taste';

	/** The taste profile's internals: which one is in use, how it was built, and from what. */
	let { status, onClose }: { status: TasteStatus; onClose: () => void } = $props();

	const SOURCES: Record<string, string> = {
		seed: 'from your library posters',
		rebuild: 'rebuilt from the posters it learns from'
	};
</script>

<Modal label="Taste profile" {onClose} maxWidth="560px" testid="profile-dialog">
	<ModalHead label="Taste profile" term="profile" {onClose} />
	<div class="body" data-testid="profile">
		{#if status.profile}
			<dl>
				<dt>Profile</dt>
				<dd>
					{status.profile.id} ·
					<code title={status.profile.sha256}>{status.profile.sha256.slice(0, 12)}</code>
				</dd>
				<dt>Built</dt>
				<dd>
					{formatWhen(status.profile.created_at)},
					{SOURCES[status.profile.source] ?? status.profile.source}
				</dd>
				<dt>Liked</dt>
				<dd>{status.profile.positives}</dd>
				<dt>Disliked</dt>
				<dd>{status.profile.negatives}</dd>
			</dl>
		{:else}
			<Notice message="No taste profile is registered yet." />
		{/if}
		<div class="block">
			<h3>Posters it learns from, by state</h3>
			<p>{exemplarCounts(status.exemplars)}</p>
		</div>
		<div class="block">
			<h3>Revision of those posters</h3>
			<p><code title={status.revision}>{status.revision.slice(0, 12)}</code></p>
		</div>
	</div>
</Modal>

<style>
	.body {
		display: flex;
		flex-direction: column;
		gap: 22px;
		padding: 22px;
		overflow-y: auto;
		font-size: 13.5px;
	}
	dl {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		gap: 10px 22px;
		margin: 0;
	}
	dt,
	h3 {
		color: var(--muted);
	}
	dd {
		margin: 0;
	}
	.block {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	h3 {
		margin: 0;
		font-size: 12.5px;
		font-weight: 500;
	}
	p {
		margin: 0;
	}
	code {
		font-family: var(--font-mono);
		font-size: 12.5px;
	}
</style>
