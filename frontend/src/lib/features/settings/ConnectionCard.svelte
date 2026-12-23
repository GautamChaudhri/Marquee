<script lang="ts">
	/** One outside service on a card of its own: its status at a glance, and its details
	 *  edited in place (ConnectionEditor). Radarr on the Connections tab, and every service
	 *  with a key on the setup page. */
	import { untrack, type Snippet } from 'svelte';
	import type { Connection } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Status from '#lib/ui/Status.svelte';
	import ConnectionEditor from './ConnectionEditor.svelte';
	import { isHttps, lastCheckLine, personalKeyLine, statusView } from './settings.ts';

	let {
		connection,
		heading = 'h2',
		checking = false,
		dirty = $bindable(false),
		onSaved,
		onCheck,
		always,
		rows,
		quietSave = false
	}: {
		connection: Connection;
		heading?: 'h2' | 'h3';
		/** The check on opening the tab is in flight. */
		checking?: boolean;
		/** The form holds changes not saved; the page asks before they are lost. */
		dirty?: boolean;
		onSaved: (entry: Connection) => void;
		/** "Test" at rest: check the stored details. */
		onCheck: () => void;
		/** Another button on the page is the gold one. */
		quietSave?: boolean;
		/** Rows the page adds that stay while the form is open (a source's switch). */
		always?: Snippet;
		/** Rows the page adds at rest (Radarr's movie counts and last sync). */
		rows?: Snippet;
	} = $props();

	const kind = $derived(connection.kind);
	const isRadarr = $derived(kind === 'radarr');
	const stored = $derived(connection.id !== null);

	// A kind with nothing stored opens straight in the form.
	let editing = $state(untrack(() => connection.id === null));
	const view = $derived(statusView(checking ? 'checking' : connection.status));

	function close() {
		editing = false;
		dirty = false;
	}
</script>

{#snippet buttons()}
	<Button busy={checking} onclick={onCheck} data-testid="{kind}-check">Test</Button>
	<Button onclick={() => (editing = true)} data-testid="{kind}-edit">Edit</Button>
{/snippet}

<Card labelledby="conn-{kind}-name" testid="connection-{kind}">
	<CardHead
		title={connection.name}
		id="conn-{kind}-name"
		as={heading}
		actions={stored && !editing ? buttons : undefined}
	>
		<Status tone={view.tone} label={view.label} testid="{kind}-status" />
		{#if !editing}<Note>{lastCheckLine(connection.checked_at)}</Note>{/if}
	</CardHead>

	{@render always?.()}
	{#if editing}
		<div class="editor">
			<ConnectionEditor {quietSave} {connection} bind:dirty {onSaved} onClose={close} />
		</div>
	{:else}
		{#if connection.detail && !checking}
			<div data-testid="{kind}-detail">
				<Notice plain tone={view.tone === 'bad' ? 'bad' : 'info'} message={connection.detail} />
			</div>
		{/if}
		{#if isRadarr}
			<Row label="Address">{connection.address}</Row>
			<Row label="Version">{connection.app_version ?? 'Unknown'}</Row>
			{#if isHttps(connection.address ?? '')}
				<Row label="Certificate validation">
					<span data-testid="radarr-certificate" class:warn={!connection.verify_tls}>
						{connection.verify_tls ? 'On' : 'Off: Any certificate accepted'}
					</span>
				</Row>
			{/if}
		{/if}
		{#if kind === 'fanart'}
			<Row label="Personal key">
				<span data-testid="fanart-personal">{personalKeyLine(connection)}</span>
			</Row>
		{/if}
		{@render rows?.()}
	{/if}
</Card>

<style>
	/* The form's first row has no line of its own. */
	.editor {
		border-top: 1px solid var(--line);
	}
	.warn {
		color: var(--warn-copy);
	}
</style>
