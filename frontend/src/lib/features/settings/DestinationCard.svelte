<script lang="ts">
	/** One notification destination: whether it is set and how its last message went, and
	 *  its address edited in place. The address is write-only, like a connection's key: the
	 *  field is always empty on open, it is sent only to test or save, and cleared after a
	 *  save or a cancel. Save waits for a delivered test of exactly the typed address. */
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type {
		NotificationsInfo,
		NotificationTarget,
		NotificationTestResult
	} from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Status from '#lib/ui/Status.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import {
		addressPlaceholder,
		canSaveAddress,
		KIND_LABELS,
		KIND_NOTES,
		lastLine,
		targetState
	} from './notify.ts';
	import { ENTRY_WIDTH } from './settings.ts';

	let {
		target,
		dirty = $bindable(false),
		onChanged
	}: {
		target: NotificationTarget;
		dirty?: boolean;
		onChanged: (info: NotificationsInfo) => void;
	} = $props();

	const kind = $derived(target.kind);
	const label = $derived(KIND_LABELS[target.kind]);
	const status = $derived(targetState(target));
	const prefix = $derived(`notify-${target.kind}`);

	let editing = $state(untrack(() => !target.readable && target.set));
	let address = $state('');
	let result = $state<NotificationTestResult | null>(null);
	let failure = $state<string | null>(null);
	/** The address the last delivered test went to; null until one is delivered. */
	let delivered = $state<string | null>(null);
	let testing = $state(false);
	let saving = $state(false);
	let confirmRemove = $state(false);

	const canSave = $derived(canSaveAddress(address, delivered));
	$effect(() => {
		dirty = editing && address.trim() !== '';
	});

	// Editing the address clears the test that went before.
	let testedAddress: string | null = null;
	$effect(() => {
		const now = address.trim();
		if (testedAddress !== null && now !== testedAddress) {
			testedAddress = null;
			delivered = null;
			result = null;
			failure = null;
		}
	});

	function open() {
		address = '';
		result = null;
		failure = null;
		delivered = null;
		editing = true;
	}

	function close() {
		address = '';
		result = null;
		failure = null;
		delivered = null;
		testedAddress = null;
		editing = false;
	}

	async function test() {
		testing = true;
		failure = null;
		const typed = address.trim();
		const outcome = await call(
			api.POST('/api/notifications/targets/{kind}/test', {
				params: { path: { kind } },
				body: { address: typed === '' ? null : typed }
			})
		);
		testing = false;
		if (!outcome.ok) {
			failure = outcome.message;
			result = null;
			return;
		}
		result = outcome.data;
		testedAddress = typed;
		delivered = outcome.data.delivered && typed !== '' ? typed : null;
		if (typed === '') {
			// A test of the stored address: the card's last message changed.
			const info = await call(api.GET('/api/notifications'));
			if (info.ok) onChanged(info.data);
		}
	}

	async function save() {
		saving = true;
		const outcome = await call(
			api.PUT('/api/notifications/targets/{kind}', {
				params: { path: { kind } },
				body: { address: address.trim() }
			})
		);
		saving = false;
		if (!outcome.ok) {
			failure = outcome.message;
			return;
		}
		close();
		onChanged(outcome.data);
		toast(`${label}: Saved`, 'good');
	}

	async function remove() {
		confirmRemove = false;
		const outcome = await call(
			api.DELETE('/api/notifications/targets/{kind}', { params: { path: { kind } } })
		);
		if (!outcome.ok) {
			toast(`${label} not removed: ${outcome.message}`, 'bad');
			return;
		}
		close();
		onChanged(outcome.data);
		toast(`${label}: Removed`, 'good');
	}
</script>

{#snippet removal()}
	<Button variant="danger" onclick={() => (confirmRemove = true)} data-testid="{prefix}-remove"
		>Remove</Button
	>
{/snippet}

<Card labelledby="{prefix}-name" testid={prefix}>
	<CardHead title={label} id="{prefix}-name">
		<Status tone={status.tone} label={status.label} testid="{prefix}-state" />
		{#snippet actions()}
			{#if !editing}
				{#if target.set && target.readable}
					<Button busy={testing} onclick={test} data-testid="{prefix}-send-test">Send test</Button>
				{/if}
				<Button onclick={open} data-testid="{prefix}-edit">{target.set ? 'Edit' : 'Set up'}</Button>
			{/if}
		{/snippet}
	</CardHead>

	{#if target.set}
		<Row label="Last message"><span data-testid="{prefix}-last">{lastLine(target)}</span></Row>
	{:else if !editing}
		<CardFoot>{KIND_NOTES[kind]}</CardFoot>
	{/if}
	{#if !editing && result}
		<CardFoot>
			<Note live tone={result.delivered ? 'good' : 'bad'} testid="{prefix}-result"
				>Test: {result.outcome}</Note
			>
		</CardFoot>
	{/if}

	{#if editing}
		{#if target.set && !target.readable}
			<Notice
				plain
				tone="bad"
				message="Stored address unreadable: Enter it again."
				testid="{prefix}-unreadable"
			/>
		{/if}
		<Row label="Address" for="{prefix}-address" note={target.set ? null : KIND_NOTES[kind]}>
			<TextField
				type="password"
				autocomplete="off"
				spellcheck="false"
				placeholder={addressPlaceholder(target)}
				bind:value={address}
				width={ENTRY_WIDTH}
				data-testid="{prefix}-address"
			/>
		</Row>
		<CardFoot removal={target.set ? removal : undefined}>
			<Note
				live
				tone={failure || (result && !result.delivered) ? 'bad' : result ? 'good' : 'muted'}
				testid="{prefix}-form-line"
			>
				{failure ?? (result ? `Test: ${result.outcome}` : 'Save requires a delivered test')}
			</Note>
			{#snippet actions()}
				<Button onclick={close} data-testid="{prefix}-cancel">Cancel</Button>
				<Button
					busy={testing}
					disabled={address.trim() === '' && !(target.set && target.readable)}
					onclick={test}
					data-testid="{prefix}-test">Send test</Button
				>
				<Button
					variant="primary"
					busy={saving}
					disabled={!canSave}
					onclick={save}
					data-testid="{prefix}-save">Save</Button
				>
			{/snippet}
		</CardFoot>
	{/if}
</Card>

<ConfirmDialog
	open={confirmRemove}
	title="Remove {label}?"
	message="Deletes the stored address and any unsent messages."
	confirmLabel="Remove"
	tone="bad"
	onConfirm={remove}
	onCancel={() => (confirmRemove = false)}
/>
