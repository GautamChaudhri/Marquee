<script lang="ts">
	/** The end of the Automation and Backups tabs: whether anything differs from what is
	 *  stored, and Revert and Save, both disabled until something does. */
	import Button from '#lib/ui/Button.svelte';

	let {
		dirty,
		valid = true,
		saving = false,
		note,
		onSave,
		onRevert
	}: {
		dirty: boolean;
		valid?: boolean;
		saving?: boolean;
		/** One line under the buttons, such as when a save applies. */
		note?: string;
		onSave: () => void;
		onRevert: () => void;
	} = $props();
</script>

<div class="foot" data-testid="save-footer">
	<span class="state" class:dirty data-testid="save-state">
		{dirty ? 'Unsaved changes' : 'No changes'}
	</span>
	<Button disabled={!dirty || saving} onclick={onRevert} data-testid="revert">Revert</Button>
	<Button
		variant="primary"
		disabled={!dirty || !valid}
		busy={saving}
		onclick={onSave}
		data-testid="save">Save</Button
	>
</div>
{#if note}<p class="note" data-testid="save-note">{note}</p>{/if}

<style>
	.foot {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 8px;
		margin-top: 4px;
	}
	.state {
		margin-right: 4px;
		font-size: 12.5px;
		color: var(--faint);
	}
	.note {
		margin: 6px 0 0;
		text-align: right;
		font-size: 12px;
		color: var(--faint);
	}
	.state.dirty {
		color: var(--gold-copy);
	}
</style>
