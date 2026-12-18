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
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import {
		addressPlaceholder,
		canSaveAddress,
		KIND_LABELS,
		KIND_NOTES,
		KIND_STATUS,
		lastLine,
		targetState
	} from './notify.ts';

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
			toast(`${label}: Not removed: ${outcome.message}`, 'bad');
			return;
		}
		close();
		onChanged(outcome.data);
		toast(`${label}: Removed`, 'good');
	}
</script>

<section class="st-card" aria-labelledby="{prefix}-name" data-testid={prefix}>
	<div class="st-head">
		<h3 id="{prefix}-name">{label}</h3>
		<span class="state" data-testid="{prefix}-state">
			<StatusDot label={status.label} tone={status.tone} inline quiet />{status.label}
		</span>
		<span class="end">
			{#if !editing}
				{#if target.set && target.readable}
					<Button busy={testing} onclick={test} data-testid="{prefix}-send-test">Send test</Button>
				{/if}
				<Button onclick={open} data-testid="{prefix}-edit">{target.set ? 'Edit' : 'Set up'}</Button>
			{/if}
		</span>
	</div>

	<p class="st-note" data-testid="{prefix}-status">{KIND_STATUS[kind]}</p>
	{#if target.set}
		<div class="st-row">
			<span class="st-note" data-testid="{prefix}-last">{lastLine(target)}</span>
		</div>
	{:else if !editing}
		<p class="st-note note">{KIND_NOTES[kind]}</p>
	{/if}
	{#if !editing && result}
		<p
			class="st-note line"
			class:good={result.delivered}
			class:bad={!result.delivered}
			data-testid="{prefix}-result"
		>
			Test: {result.outcome}
		</p>
	{/if}

	{#if editing}
		<div class="form">
			{#if target.set && !target.readable}
				<p class="st-note bad" data-testid="{prefix}-unreadable">
					Address unreadable: enter it again.
				</p>
			{/if}
			<label for="{prefix}-address">Address</label>
			<input
				id="{prefix}-address"
				class="control"
				type="password"
				autocomplete="off"
				spellcheck="false"
				placeholder={addressPlaceholder(target)}
				bind:value={address}
				data-testid="{prefix}-address"
			/>
			{#if !target.set}<p class="st-note note">{KIND_NOTES[kind]}</p>{/if}
			<div class="actions">
				<span
					class="st-note line"
					class:good={result?.delivered}
					class:bad={failure !== null || (result !== null && !result.delivered)}
					data-testid="{prefix}-form-line"
				>
					{#if failure}
						{failure}
					{:else if result}
						Test: {result.outcome}
					{:else}
						Save: after a delivered test
					{/if}
				</span>
				{#if target.set}
					<Button onclick={() => (confirmRemove = true)} data-testid="{prefix}-remove"
						>Remove</Button
					>
				{/if}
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
			</div>
		</div>
	{/if}
</section>

<ConfirmDialog
	open={confirmRemove}
	title="Remove {label}?"
	message="The address is forgotten, and messages not yet sent to it are dropped."
	confirmLabel="Remove"
	tone="bad"
	onConfirm={remove}
	onCancel={() => (confirmRemove = false)}
/>

<style>
	.state {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 12.5px;
		color: var(--muted);
	}
	.end {
		display: inline-flex;
		gap: 8px;
		margin-left: auto;
	}
	.note {
		margin: 2px 0 0;
	}
	.line {
		margin: 0;
	}
	.good {
		color: var(--good);
	}
	.bad {
		color: var(--bad);
	}
	.form {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-top: 10px;
		border-top: 1px solid var(--line);
	}
	.form label {
		font-size: 13px;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 4px;
	}
	.actions .line {
		flex: 1 1 200px;
	}
</style>
