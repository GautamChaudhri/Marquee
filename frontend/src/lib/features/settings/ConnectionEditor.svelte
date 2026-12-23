<script lang="ts">
	/** The form of one outside service: on its card (ConnectionCard) or under its row
	 *  (SourceRow). The key or token is write-only: the field is always empty on open, it is
	 *  sent only to test or save, and it is gone when the form closes. "Save" waits for a
	 *  passed test of exactly the values in the form; the server tests again itself. */
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { Connection, ConnectionTestResult } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import Checkbox from '#lib/ui/Checkbox.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import {
		canSave,
		ENTRY_WIDTH,
		formFingerprint,
		isDirty,
		isHttps,
		keyPlaceholder,
		keyRequired,
		PERSONAL_KEY_LABEL,
		personalPlaceholder,
		resultLine,
		SECRET_LABELS,
		verifySent,
		type ConnectionForm
	} from './settings.ts';

	let {
		connection,
		dirty = $bindable(false),
		onSaved,
		onClose,
		quietSave = false
	}: {
		connection: Connection;
		/** The form holds changes not saved; the page asks before they are lost. */
		dirty?: boolean;
		onSaved: (entry: Connection) => void;
		/** After a save, and on Cancel (offered once something is stored). */
		onClose: () => void;
		/** Another button on the page is the gold one. */
		quietSave?: boolean;
	} = $props();

	const kind = $derived(connection.kind);
	const isRadarr = $derived(kind === 'radarr');
	const isFanart = $derived(kind === 'fanart');
	const stored = $derived(connection.id !== null);
	const prefix = $derived(`conn-${kind}-field`);

	let form = $state<ConnectionForm>(
		untrack(() => ({
			name: connection.name,
			address: connection.address ?? '',
			key: '',
			personal: '',
			dropPersonal: false,
			verifyTls: connection.verify_tls ?? true
		}))
	);
	let result = $state<ConnectionTestResult | null>(null);
	/** The fingerprint of the values the last passing test tested; null until one passes. */
	let passed = $state<string | null>(null);
	let testing = $state(false);
	let saving = $state(false);
	let failure = $state<string | null>(null);

	const needsKey = $derived(keyRequired(form, connection));
	/** The address moved to another origin: the stored key will not be sent there. */
	const addressMoved = $derived(connection.key_set && needsKey);
	const testAllowed = $derived(!needsKey || form.key !== '');
	const saveAllowed = $derived(canSave(form, passed, { needsKey }));
	/** The certificate switch shows for Radarr at an https address only. */
	const certificateRow = $derived(isRadarr && isHttps(form.address));

	$effect(() => {
		dirty = stored ? isDirty(form, connection) : form.key !== '' || form.address !== '';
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
		onSaved(saved.data);
		onClose();
	}
</script>

{#snippet moved()}
	<span class="warn">Address changed: Enter the API key again.</span>
{/snippet}
{#snippet unchecked()}
	<span class="warn"
		>Any certificate is accepted. The connection is not protected from interception.</span
	>
{/snippet}

<form
	autocomplete="off"
	onsubmit={(event) => {
		event.preventDefault();
		if (saveAllowed) void save();
	}}
>
	<Row label="Name" for="{prefix}-name">
		<TextField bind:value={form.name} maxlength={60} width={ENTRY_WIDTH} />
	</Row>
	{#if isRadarr}
		<Row label="Address" for="{prefix}-address">
			<TextField
				type="url"
				inputmode="url"
				spellcheck="false"
				placeholder="http://radarr.local:7878"
				bind:value={form.address}
				width={ENTRY_WIDTH}
				data-testid="{kind}-address"
			/>
		</Row>
		{#if certificateRow}
			<Row
				label="Certificate validation"
				note={form.verifyTls ? null : unchecked}
				noteTestid="radarr-verify-warning"
			>
				<Switch
					bind:checked={form.verifyTls}
					label={form.verifyTls ? 'On' : 'Off'}
					testid="radarr-verify-tls"
				/>
			</Row>
		{/if}
	{/if}
	<Row
		label={SECRET_LABELS[kind]}
		for="{prefix}-key"
		note={addressMoved ? moved : null}
		noteTestid="{kind}-key-why"
	>
		<TextField
			type="password"
			autocomplete="off"
			spellcheck="false"
			placeholder={keyPlaceholder(connection, needsKey)}
			required={needsKey}
			bind:value={form.key}
			width={ENTRY_WIDTH}
			data-testid="{kind}-key"
		/>
	</Row>
	{#if isFanart}
		<Row label={PERSONAL_KEY_LABEL} for="{prefix}-personal">
			<TextField
				type="password"
				autocomplete="off"
				spellcheck="false"
				placeholder={personalPlaceholder(connection)}
				disabled={form.dropPersonal}
				bind:value={form.personal}
				width={ENTRY_WIDTH}
				data-testid="fanart-personal-key"
			/>
			{#if connection.personal_key_set}
				<div>
					<Checkbox
						bind:checked={form.dropPersonal}
						label="Remove stored personal key"
						testid="fanart-drop-personal"
					/>
				</div>
			{/if}
		</Row>
	{/if}

	<CardFoot>
		<Note
			live
			tone={failure ? 'bad' : result ? (result.status === 'connected' ? 'good' : 'bad') : 'muted'}
			testid="{kind}-result"
		>
			{failure ?? (result ? resultLine(result) : 'Save requires a passed test')}
		</Note>
		{#snippet actions()}
			{#if stored}<Button onclick={onClose} data-testid="{kind}-cancel">Cancel</Button>{/if}
			<Button busy={testing} disabled={!testAllowed} onclick={test} data-testid="{kind}-test"
				>Test</Button
			>
			<Button
				type="submit"
				variant={quietSave ? 'secondary' : 'primary'}
				busy={saving}
				disabled={!saveAllowed}
				data-testid="{kind}-save">Save</Button
			>
		{/snippet}
	</CardFoot>
</form>

<style>
	.warn {
		color: var(--warn-copy);
	}
</style>
