<script lang="ts">
	import type { TasteStatus } from '#lib/api/types.ts';
	import { lastEvaluation } from '#lib/features/taste/evaluation.ts';
	import { formatWhen } from '#lib/format.ts';
	import FactList from '#lib/ui/FactList.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';

	/** The taste profile's internals, as one list: which one is in use, when and how it was
	 *  built, what it holds, when it was last measured by a blind evaluation, and the revision
	 *  of the posters it learns from. */
	let { status, onClose }: { status: TasteStatus; onClose: () => void } = $props();

	const SOURCES: Record<string, string> = {
		seed: 'Library posters',
		rebuild: 'Training posters'
	};
	const profile = $derived(status.profile);
</script>

<Modal label="Taste profile" {onClose} maxWidth="440px" testid="profile-dialog">
	{#snippet head()}<ModalHead label="Taste profile" {onClose} />{/snippet}
	{#if profile}
		{#snippet hash()}<span title={profile.sha256}>{profile.sha256.slice(0, 12)}</span>{/snippet}
		{#snippet revision()}<span title={status.revision}>{status.revision.slice(0, 12)}</span
			>{/snippet}
		<FactList
			ruled
			testid="profile"
			facts={[
				{ label: 'Profile', value: profile.id },
				{ label: 'Built', value: formatWhen(profile.created_at) },
				{ label: 'Built from', value: SOURCES[profile.source] ?? profile.source },
				{
					label: 'Posters',
					value:
						`Liked: ${profile.positives}` +
						(profile.negatives > 0 ? ` · Disliked: ${profile.negatives}` : '')
				},
				{ label: 'Last blind evaluation', value: lastEvaluation(status.evaluation.latest) },
				{ label: 'Hash', value: hash, mono: true },
				{ label: 'Revision', value: revision, mono: true }
			]}
		/>
	{/if}
</Modal>
