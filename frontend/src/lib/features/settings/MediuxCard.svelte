<script lang="ts">
	/** Mediux on a card of its own, for the setup page. It needs no key: its card is the switch
	 *  that lets runs ask it for posters, and the last check of its service (its configuration
	 *  route, asked by the worker every 15 minutes while the switch is on, or by Test here). */
	import type { PosterSources } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Status from '#lib/ui/Status.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import { lastCheckLine, sourceStatusView } from './settings.ts';

	let {
		sources,
		heading = 'h2',
		checking = false,
		saving = false,
		onCheck,
		onSwitch
	}: {
		sources: PosterSources;
		heading?: 'h2' | 'h3';
		checking?: boolean;
		saving?: boolean;
		onCheck: () => void;
		onSwitch: (on: boolean) => void;
	} = $props();

	const view = $derived(sourceStatusView(checking ? 'checking' : sources.mediux.status));
</script>

<Card labelledby="conn-mediux-name" testid="connection-mediux">
	<CardHead title="Mediux" id="conn-mediux-name" as={heading}>
		<Status tone={view.tone} label={view.label} testid="mediux-status" />
		<Note>{lastCheckLine(sources.mediux.checked_at)}</Note>
		{#snippet actions()}
			<Button busy={checking} onclick={onCheck} data-testid="mediux-check">Test</Button>
		{/snippet}
	</CardHead>
	{#if sources.mediux.detail && !checking}
		<div data-testid="mediux-detail">
			<Notice plain tone={view.tone === 'bad' ? 'bad' : 'info'} message={sources.mediux.detail} />
		</div>
	{/if}
	<Row label="Key">Not required</Row>
	<Row label="Used in runs" compact>
		{#snippet end()}
			<Switch
				checked={sources.mediux_enabled}
				label={sources.mediux_enabled ? 'On' : 'Off'}
				disabled={saving}
				onchange={onSwitch}
				testid="mediux-switch"
			/>
		{/snippet}
	</Row>
</Card>
