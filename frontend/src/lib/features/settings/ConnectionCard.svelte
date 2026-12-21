<script lang="ts">
	/** One outside service on the Connections tab: its status at a glance, and its details
	 *  edited in place. The key or token is write-only: the field is always empty on open, it
	 *  is sent only to test or save, and it is cleared after a save or a cancel. "Save" waits
	 *  for a passed test of exactly the values in the form; the server tests again itself. */
	import { untrack, type Snippet } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, ConnectionTestResult } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import {
		canSave,
		envNote,
		formFingerprint,
		isDirty,
		isHttps,
		keyPlaceholder,
		keyRequired,
		personalKeyLine,
		personalPlaceholder,
		resultLine,
		secretLabel,
		statusView,
		verifySent,
		type ConnectionForm
	} from './settings.ts';
	import Switch from '#lib/ui/Switch.svelte';

	let {
		connection,
		checking = false,
		dirty = $bindable(false),
		onSaved,
		onCheck,
		facts,
		actions
	}: {
		connection: Connection;
		/** The check on opening the tab is in flight. */
		checking?: boolean;
		/** The form holds changes not saved; the page asks before they are lost. */
		dirty?: boolean;
		onSaved: (entry: Connection) => void;
		/** "Test" at rest: check the stored details. */
		onCheck: () => void;
		/** Rows the page adds at rest (Radarr's movie counts and last sync). */
		facts?: Snippet;
		/** Buttons the page adds at rest (Radarr's "Sync now"). */
		actions?: Snippet;
	} = $props();

	const kind = $derived(connection.kind);
	const isRadarr = $derived(kind === 'radarr');
	const isFanart = $derived(kind === 'fanart');
	const stored = $derived(connection.id !== null);
	const prefix = $derived(`conn-${kind}`);

	function blank(): ConnectionForm {
		return {
			name: connection.name,
			address: connection.address ?? '',
			key: '',
			personal: '',
			dropPersonal: false,
			verifyTls: connection.verify_tls ?? true
		};
	}

	// A kind with nothing stored opens straight in the form.
	let editing = $state(untrack(() => connection.id === null));
	let form = $state<ConnectionForm>(untrack(blank));
	let result = $state<ConnectionTestResult | null>(null);
	/** The fingerprint of the values the last passing test tested; null until one passes. */
	let passed = $state<string | null>(null);
	let testing = $state(false);
	let saving = $state(false);
	let failure = $state<string | null>(null);

	const view = $derived(statusView(checking ? 'checking' : connection.status));
	const needsKey = $derived(keyRequired(form, connection));
	/** The address moved to another origin: the stored key will not be sent there. */
	const addressMoved = $derived(connection.key_set && needsKey);
	const testAllowed = $derived(!needsKey || form.key !== '');
	const saveAllowed = $derived(canSave(form, passed, { needsKey }));
	const hasChanges = $derived(
		stored ? isDirty(form, connection) : form.key !== '' || form.address !== ''
	);
	/** The certificate switch shows for Radarr at an https address only. */
	const certificateRow = $derived(isRadarr && isHttps(form.address));
	const storedHttps = $derived(isRadarr && isHttps(connection.address ?? ''));

	$effect(() => {
		dirty = editing && hasChanges;
	});

	// Editing any field clears the passed test and its result.
	let tested: string | null = null;
	$effect(() => {
		const now = formFingerprint(form);
		if (tested !== null && now !== tested) {
			tested = null;
			passed = null;
			result = null;
			failure = null;
		}
	});

	function edit() {
		form = blank();
		result = null;
		passed = null;
		failure = null;
		editing = true;
	}

	function cancel() {
		form = blank();
		result = null;
		passed = null;
		failure = null;
		tested = null;
		editing = !stored;
	}

	/** fanart.tv's personal key as the API takes it: empty removes it, null keeps the stored. */
	function personalSent(values: typeof form): string | null {
		if (values.dropPersonal) return '';
		return values.personal ? values.personal : null;
	}

	async function test() {
		testing = true;
		failure = null;
		const sent = { ...form };
		const outcome = await call(
			api.POST('/api/connections/test', {
				body: {
					kind,
					address: isRadarr ? sent.address : null,
					api_key: sent.key === '' ? null : sent.key,
					personal_key: isFanart ? personalSent(sent) : null,
					verify_tls: isRadarr ? verifySent(sent) : null,
					id: connection.id
				}
			})
		);
		testing = false;
		if (!outcome.ok) {
			failure = outcome.message;
			return;
		}
		result = outcome.data;
		tested = formFingerprint(sent);
		passed = outcome.data.status === 'connected' ? tested : null;
	}

	async function save() {
		saving = true;
		failure = null;
		const body = {
			kind,
			name: form.name,
			address: isRadarr ? form.address : null,
			api_key: form.key === '' ? null : form.key,
			personal_key: isFanart ? personalSent(form) : null,
			verify_tls: isRadarr ? verifySent(form) : null
		};
		const saved = stored
			? await call(
					api.PUT('/api/connections/{connection_id}', {
						params: { path: { connection_id: connection.id! } },
						body
					})
				)
			: await call(api.POST('/api/connections', { body }));
		saving = false;
		if (!saved.ok) {
			// The server tested again and refused, or refused the values: say why, keep the form.
			failure = saved.message;
			passed = null;
			return;
		}
		form = { ...form, key: '', personal: '', dropPersonal: false };
		result = null;
		passed = null;
		tested = null;
		editing = false;
		onSaved(saved.data);
	}
</script>

<section class="card" aria-labelledby="{prefix}-name" data-testid="connection-{kind}">
	<header>
		<h2 id="{prefix}-name">{connection.name}</h2>
		<span class="status {view.tone}" data-testid="{kind}-status">
			<StatusDot inline quiet tone={view.tone} label={view.label} />
			{view.label}
		</span>
		{#if stored && !editing}
			<div class="buttons">
				<Button busy={checking} onclick={onCheck} data-testid="{kind}-check">Test</Button>
				<Button onclick={edit} data-testid="{kind}-edit">Edit</Button>
				{#if actions}{@render actions()}{/if}
			</div>
		{/if}
	</header>

	{#if !editing && connection.detail && !checking}
		<div class="detail" data-testid="{kind}-detail">
			<Notice tone={view.tone === 'bad' ? 'bad' : 'info'} message={connection.detail} />
		</div>
	{/if}

	{#if !editing}
		<dl>
			{#if isRadarr}
				<dt>Address</dt>
				<dd>{connection.address}</dd>
				<dt>Version</dt>
				<dd>{connection.app_version ?? 'Unknown'}</dd>
				{#if storedHttps}
					<dt>Certificate validation</dt>
					<dd data-testid="radarr-certificate" class:warn={!connection.verify_tls}>
						{connection.verify_tls ? 'On' : 'Off: any certificate from Radarr is accepted'}
					</dd>
				{/if}
			{/if}
			{#if isFanart && stored}
				<dt>Personal key</dt>
				<dd data-testid="fanart-personal">{personalKeyLine(connection)}</dd>
			{/if}
			{#if facts}{@render facts()}{/if}
			<dt>Checked</dt>
			<dd>{connection.checked_at ? formatWhen(connection.checked_at) : 'Never'}</dd>
		</dl>
		{#if connection.env_ignored}
			<p class="env" data-testid="{kind}-env-note">{envNote(kind)}</p>
		{/if}
	{:else}
		<form
			class="edit"
			autocomplete="off"
			onsubmit={(event) => {
				event.preventDefault();
				if (saveAllowed) void save();
			}}
		>
			<label for="{prefix}-field-name">Name</label>
			<input id="{prefix}-field-name" type="text" bind:value={form.name} maxlength="60" />
			{#if isRadarr}
				<label for="{prefix}-field-address">Address</label>
				<input
					id="{prefix}-field-address"
					type="url"
					inputmode="url"
					spellcheck="false"
					placeholder="http://radarr.local:7878"
					bind:value={form.address}
					data-testid="{kind}-address"
				/>
				{#if certificateRow}
					<span class="label" id="{prefix}-certificate-label">Certificate validation</span>
					<span class="toggle">
						<Switch
							bind:checked={form.verifyTls}
							label={form.verifyTls ? 'On' : 'Off'}
							testid="radarr-verify-tls"
						/>
					</span>
					{#if !form.verifyTls}
						<p class="why" data-testid="radarr-verify-warning">
							Any certificate from this Radarr is accepted: the connection is not protected from
							interception.
						</p>
					{/if}
				{/if}
			{/if}
			<label for="{prefix}-field-key">{secretLabel(kind)}</label>
			<input
				id="{prefix}-field-key"
				type="password"
				autocomplete="off"
				spellcheck="false"
				placeholder={keyPlaceholder(connection, needsKey)}
				required={needsKey}
				aria-describedby={addressMoved ? `${prefix}-key-why` : undefined}
				bind:value={form.key}
				data-testid="{kind}-key"
			/>

			{#if isFanart}
				<label for="{prefix}-field-personal">Personal key</label>
				<input
					id="{prefix}-field-personal"
					type="password"
					autocomplete="off"
					spellcheck="false"
					placeholder={personalPlaceholder(connection)}
					disabled={form.dropPersonal}
					bind:value={form.personal}
					data-testid="fanart-personal-key"
				/>
				{#if connection.personal_key_set}
					<span></span>
					<label class="check">
						<input
							type="checkbox"
							bind:checked={form.dropPersonal}
							data-testid="fanart-drop-personal"
						/>
						Remove the personal key
					</label>
				{/if}
			{/if}

			{#if addressMoved}
				<p class="why" id="{prefix}-key-why" data-testid="{kind}-key-why">
					Address changed. Enter the API key again.
				</p>
			{/if}

			<div class="outcome" role="status" aria-live="polite" data-testid="{kind}-result">
				{#if failure}
					<span class="bad">{failure}</span>
				{:else if result}
					<span class:good={result.status === 'connected'} class:bad={result.status !== 'connected'}
						>{resultLine(result)}</span
					>
				{:else}
					<span class="hint">Run Test to enable Save.</span>
				{/if}
			</div>

			<div class="buttons">
				{#if stored}<Button onclick={cancel} data-testid="{kind}-cancel">Cancel</Button>{/if}
				<Button busy={testing} disabled={!testAllowed} onclick={test} data-testid="{kind}-test"
					>Test</Button
				>
				<Button
					type="submit"
					variant="primary"
					busy={saving}
					disabled={!saveAllowed}
					data-testid="{kind}-save">Save</Button
				>
			</div>
		</form>
	{/if}
</section>

<style>
	.card {
		background: var(--panel);
		border: 1px solid var(--line);
		border-radius: var(--radius);
		padding: 16px 18px 18px;
	}
	header {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 14px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 650;
	}
	.status {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		font-size: 13px;
		font-weight: 600;
	}
	.status.good {
		color: var(--good);
	}
	.status.bad {
		color: var(--bad);
	}
	.status.muted {
		color: var(--muted);
	}
	.buttons {
		margin-left: auto;
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.detail {
		margin-top: 12px;
	}
	dl {
		display: grid;
		grid-template-columns: minmax(110px, 160px) minmax(0, 1fr);
		margin: 14px 0 0;
		font-size: 13px;
	}
	dl :global(dt),
	dl :global(dd) {
		margin: 0;
		padding: 8px 0;
		border-top: 1px solid var(--line);
		overflow-wrap: anywhere;
	}
	dl :global(dt) {
		color: var(--muted);
		padding-right: 12px;
	}
	dl :global(dd a) {
		color: var(--gold-copy);
	}
	.env {
		margin: 10px 0 0;
		font-size: 12px;
		color: var(--muted);
	}
	.edit {
		display: grid;
		grid-template-columns: minmax(90px, 140px) minmax(0, 1fr);
		align-items: center;
		gap: 10px 14px;
		margin-top: 14px;
		max-width: 640px;
	}
	label,
	.label {
		font-size: 13px;
		color: var(--muted);
	}
	dd.warn {
		color: var(--warn-copy);
	}
	label.check {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		color: var(--text);
	}
	label.check input {
		width: auto;
		height: auto;
		margin: 0;
	}
	input {
		height: 34px;
		padding: 0 10px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--ink);
		color: var(--text);
		font-size: 13px;
		min-width: 0;
	}
	input:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.why {
		grid-column: 2;
		margin: -4px 0 0;
		font-size: 12px;
		color: var(--warn-copy);
	}
	.outcome {
		grid-column: 1 / -1;
		font-size: 13px;
		min-height: 20px;
	}
	.outcome .good {
		color: var(--good);
	}
	.outcome .bad {
		color: var(--bad);
	}
	.hint {
		color: var(--faint);
	}
	.edit .buttons {
		grid-column: 1 / -1;
		justify-content: flex-end;
	}
	@media (max-width: 560px) {
		dl,
		.edit {
			grid-template-columns: minmax(0, 1fr);
		}
		dl :global(dt) {
			padding-bottom: 0;
			border-bottom: 0;
		}
		dl :global(dd) {
			border-top: 0;
			padding-top: 2px;
		}
		.edit label {
			margin-bottom: -6px;
		}
		.why {
			grid-column: 1;
		}
		.buttons {
			margin-left: 0;
			width: 100%;
		}
	}
</style>
