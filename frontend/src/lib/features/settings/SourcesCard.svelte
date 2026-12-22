<script lang="ts">
	/** The poster and metadata sources on one card, a line each (SourceRow): TMDB, which every
	 *  run asks, then fanart.tv (once it has a key) and Mediux with the switch that lets runs ask
	 *  them. Each
	 *  service with a key opens its form under its own line. */
	import { SvelteSet } from 'svelte/reactivity';
	import { untrack } from 'svelte';
	import type { Connection, PosterSources } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import ConnectionEditor from './ConnectionEditor.svelte';
	import SourceRow from './SourceRow.svelte';
	import { personalKeyLine, sourceStatusView, statusView, storedKeyLine } from './settings.ts';

	let {
		labelledby,
		items,
		sources,
		checking,
		mediuxChecking = false,
		saving = false,
		dirty = $bindable(),
		onSaved,
		onCheck,
		onCheckMediux,
		onSwitch
	}: {
		labelledby: string;
		/** The sources with a stored key: TMDB and fanart.tv. */
		items: Connection[];
		/** The switches and Mediux's last check; null until they are read. */
		sources: PosterSources | null;
		/** Ids of the connections being checked. */
		checking: ReadonlySet<number>;
		mediuxChecking?: boolean;
		saving?: boolean;
		/** By kind: its form holds changes not saved. */
		dirty: Record<string, boolean>;
		onSaved: (entry: Connection) => void;
		onCheck: (entry: Connection) => void;
		onCheckMediux: () => void;
		onSwitch: (which: 'fanart' | 'mediux', on: boolean) => void;
	} = $props();

	// A source with nothing stored opens straight in its form.
	const editing = new SvelteSet(
		untrack(() => items.filter((item) => item.id === null).map((item) => item.kind))
	);

	function close(item: Connection) {
		editing.delete(item.kind);
		dirty[item.kind] = false;
	}
</script>

{#snippet sourceSwitch(which: 'fanart' | 'mediux', on: boolean)}
	<Switch
		checked={on}
		label={on ? 'On' : 'Off'}
		labelledby="conn-{which}-name conn-{which}-used"
		disabled={saving}
		onchange={(next) => onSwitch(which, next)}
		testid="{which}-switch"
	/>
{/snippet}

<Card {labelledby} testid="sources">
	<div class="box">
		<div class="sources">
			<div class="head" aria-hidden="true">
				<span>Source</span><span>Status</span><span>Key</span><span>Used in runs</span>
			</div>
			{#each items as item (item.kind)}
				{@const busy = item.id !== null && checking.has(item.id)}
				{@const open = editing.has(item.kind)}
				{#snippet buttons()}
					<Button size="sm" {busy} onclick={() => onCheck(item)} data-testid="{item.kind}-check"
						>Test</Button
					>
					<Button size="sm" onclick={() => editing.add(item.kind)} data-testid="{item.kind}-edit"
						>Edit</Button
					>
				{/snippet}
				{#snippet form()}
					<ConnectionEditor
						connection={item}
						bind:dirty={dirty[item.kind]}
						{onSaved}
						onClose={() => close(item)}
					/>
				{/snippet}
				<SourceRow
					kind={item.kind}
					name={item.name}
					view={statusView(busy ? 'checking' : item.status)}
					checkedAt={item.checked_at}
					detail={open || busy ? null : item.detail}
					actions={item.id !== null && !open ? buttons : undefined}
					form={open ? form : undefined}
				>
					{#snippet key()}
						{storedKeyLine(item)}
						{#if item.kind === 'fanart' && item.id !== null}
							<Note
								>Personal key: <span data-testid="fanart-personal">{personalKeyLine(item)}</span
								></Note
							>
						{/if}
					{/snippet}
					{#snippet used()}
						{#if item.kind !== 'fanart'}<span class="always">Always</span>
						{:else if item.id === null}<span class="always" data-testid="fanart-unused">—</span>
						{:else if sources}{@render sourceSwitch('fanart', sources.fanart_enabled)}{/if}
					{/snippet}
				</SourceRow>
			{/each}
			{#if sources}
				<SourceRow
					kind="mediux"
					name="Mediux"
					view={sourceStatusView(mediuxChecking ? 'checking' : sources.mediux.status)}
					checkedAt={sources.mediux.checked_at}
					detail={mediuxChecking ? null : sources.mediux.detail}
				>
					{#snippet key()}<span class="always">Not required</span>{/snippet}
					{#snippet used()}{@render sourceSwitch('mediux', sources.mediux_enabled)}{/snippet}
					{#snippet actions()}
						<Button
							size="sm"
							busy={mediuxChecking}
							onclick={onCheckMediux}
							data-testid="mediux-check">Test</Button
						>
					{/snippet}
				</SourceRow>
			{/if}
		</div>
	</div>
</Card>

<style>
	/* The columns give way by the card's own width, which the side menu changes too. */
	.box {
		container: sources / inline-size;
	}
	.sources {
		display: grid;
		grid-template-columns:
			minmax(80px, 170px) minmax(150px, 1.1fr) minmax(130px, 1fr) minmax(90px, 150px)
			auto;
		column-gap: var(--space-16);
	}
	.head {
		grid-column: 1 / -1;
		display: grid;
		grid-template-columns: subgrid;
		padding-bottom: var(--space-8);
		color: var(--faint);
		font-size: var(--fs-label);
	}
	.always {
		color: var(--muted);
	}
	@container sources (max-width: 720px) {
		.sources {
			grid-template-columns: minmax(0, 1fr);
		}
		.head {
			display: none;
		}
	}
</style>
