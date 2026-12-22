<script lang="ts">
	/** The frame of both text settings popups: the profiles in a list at the left with one
	 *  button under it (`add`), the chosen one beside it, anything else about the movie beneath
	 *  both (`below`), and the foot. In a narrow popup the list is a row at the top, scrolled
	 *  sideways, and the rest scrolls as one. What failed (`failure`) stands above the foot,
	 *  where it is seen however far the rest is scrolled. */
	import type { Snippet } from 'svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import { POPUP_WIDTH } from './textProfiles.ts';

	let {
		label,
		testid,
		onClose,
		list,
		add,
		below,
		failure = null,
		foot,
		footStart,
		children
	}: {
		label: string;
		testid: string;
		onClose: () => void;
		list: Snippet;
		add: Snippet;
		below?: Snippet;
		failure?: string | null;
		foot: Snippet;
		footStart?: Snippet;
		children: Snippet;
	} = $props();
</script>

<Modal {label} maxWidth={POPUP_WIDTH} {onClose} {testid} flush {foot} {footStart}>
	{#snippet head()}<ModalHead {label} {onClose} />{/snippet}
	<div class="room">
		<div class="body">
			<nav class="side" aria-label="Profiles">
				<div class="list" data-testid="profile-list">{@render list()}</div>
				<div class="add">{@render add()}</div>
			</nav>
			<div class="detail">{@render children()}</div>
			{#if below}<div class="below">{@render below()}</div>{/if}
		</div>
	</div>
	{#if failure}
		<div class="failure"><Notice tone="bad" message={failure} testid="popup-failure" /></div>
	{/if}
</Modal>

<style>
	.room {
		flex: 1 1 auto;
		display: flex;
		min-height: 0;
		container: profiles / inline-size;
	}
	.body {
		flex: 1;
		display: grid;
		grid-template-columns: 220px minmax(0, 1fr);
		grid-template-rows: minmax(0, 1fr) auto;
		min-height: 0;
	}
	.side {
		display: flex;
		flex-direction: column;
		min-height: 0;
		border-right: 1px solid var(--line);
		background: var(--ink);
	}
	.list {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		padding: var(--space-6) var(--space-12) var(--space-12);
	}
	/* The groups and their headings are the popups' own. */
	.list :global(h3) {
		margin: 0;
		padding: var(--space-12) var(--space-12) var(--space-4);
		color: var(--muted);
		font-size: var(--fs-label);
		font-weight: 500;
	}
	.add {
		flex: none;
		padding: var(--space-12);
		border-top: 1px solid var(--line);
	}
	.detail {
		min-height: 0;
		overflow-y: auto;
		padding: var(--space-16) var(--modal-pad);
	}
	.below {
		grid-column: 1 / -1;
		padding: var(--space-16) var(--modal-pad);
		border-top: 1px solid var(--line);
	}
	.failure {
		flex: none;
		padding: var(--space-12) var(--modal-pad);
		border-top: 1px solid var(--line);
	}

	@container profiles (max-width: 760px) {
		.body {
			display: block;
			overflow-y: auto;
		}
		.side {
			position: sticky;
			top: 0;
			z-index: var(--z-raised);
			flex-direction: row;
			align-items: center;
			border-right: 0;
			border-bottom: 1px solid var(--line);
		}
		.list,
		.list :global(.group) {
			display: flex;
			gap: var(--space-4);
		}
		/* The width of the rows' focus rings is kept inside. */
		.list {
			overflow: auto hidden;
			padding: var(--space-8) var(--space-12);
		}
		.list :global(h3) {
			display: none;
		}
		.list :global(.item) {
			flex: none;
			width: auto;
		}
		.add {
			padding: var(--space-8) var(--space-12);
			border-top: 0;
			border-left: 1px solid var(--line);
		}
		.detail {
			overflow: visible;
		}
	}
</style>
