<script lang="ts">
	/** The end of a tab, or of a card with a save of its own: a note at the left, such as what
	 *  a save applies to; then whether anything differs from what is stored, and Revert and
	 *  Save, both disabled until something does. */
	import Button from '#lib/ui/Button.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';

	let {
		dirty,
		valid = true,
		saving = false,
		note,
		quiet = false,
		onSave,
		onRevert
	}: {
		dirty: boolean;
		valid?: boolean;
		saving?: boolean;
		note?: string;
		/** Another button on the page is the gold one. */
		quiet?: boolean;
		onSave: () => void;
		onRevert: () => void;
	} = $props();
</script>

<div data-testid="save-footer">
	<CardFoot>
		{#if note}<span data-testid="save-note">{note}</span>{/if}
		{#snippet actions()}
			<span class="state" class:dirty data-testid="save-state">
				{dirty ? 'Unsaved changes' : 'No changes'}
			</span>
			<Button disabled={!dirty || saving} onclick={onRevert} data-testid="revert">Revert</Button>
			<Button
				variant={quiet ? 'secondary' : 'primary'}
				disabled={!dirty || !valid}
				busy={saving}
				onclick={onSave}
				data-testid="save">Save</Button
			>
		{/snippet}
	</CardFoot>
</div>

<style>
	.state {
		margin-right: var(--space-4);
		color: var(--faint);
		font-size: var(--fs-note);
	}
	.dirty {
		color: var(--gold-copy);
	}
</style>
