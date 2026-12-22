<script lang="ts">
	/** The General tab's account card: the administrator's username with Rename, and Change
	 *  password (current, new, confirm). A password change signs out every other browser; this
	 *  one stays signed in. Each acts at once, apart from the tab's Save.
	 *
	 *  Passwords live only in this component's state while the form is open and are cleared
	 *  when it closes. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { AccountInfo } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import {
		changeProblem,
		changeRefused,
		PASSWORD_MAX,
		type PasswordRefusal,
		USERNAME_MAX,
		usernameProblem
	} from './account.ts';
	import { ENTRY_WIDTH } from './settings.ts';

	let info = $state<AccountInfo | null>(null);
	let loadError = $state<string | null>(null);

	let renaming = $state(false);
	let name = $state('');
	let renameError = $state<string | null>(null);
	let renameBusy = $state(false);

	let changing = $state(false);
	let current = $state('');
	let next = $state('');
	let confirm = $state('');
	let refusal = $state<PasswordRefusal | null>(null);
	let passwordBusy = $state(false);

	async function load() {
		loadError = null;
		const result = await call(api.GET('/api/account'));
		if (result.ok) info = result.data;
		else loadError = result.message;
	}

	function startRename() {
		name = info?.username ?? '';
		renameError = null;
		renaming = true;
	}

	async function rename(event: SubmitEvent) {
		event.preventDefault();
		renameError = usernameProblem(name);
		if (renameError) return;
		renameBusy = true;
		const result = await call(api.PUT('/api/account', { body: { username: name.trim() } }));
		renameBusy = false;
		if (!result.ok) {
			renameError = result.message;
			return;
		}
		info = result.data;
		renaming = false;
		toast('Username: Saved', 'good');
	}

	function closePassword() {
		changing = false;
		current = '';
		next = '';
		confirm = '';
		refusal = null;
	}

	async function changePassword(event: SubmitEvent) {
		event.preventDefault();
		refusal = changeProblem(current, next, confirm, info?.username);
		if (refusal) return;
		passwordBusy = true;
		const result = await call(
			api.PUT('/api/account/password', {
				body: { current_password: current, new_password: next }
			})
		);
		passwordBusy = false;
		if (!result.ok) {
			refusal = changeRefused(result.status, result.message);
			current = '';
			return;
		}
		closePassword();
		await load();
		toast(`Password: Changed · Sessions signed out: ${result.data.signed_out}`, 'good');
	}

	/** The refusal, for the place it is about. */
	const refusedAt = (field: PasswordRefusal['field']) =>
		refusal?.field === field ? refusal.message : null;

	onMount(() => {
		void load();
	});
</script>

<Card labelledby="account" testid="account-card">
	<CardHead title="Account" id="account" />
	{#if loadError}
		<Notice plain tone="bad" message="Failed to load: {loadError}" onRetry={load} />
	{:else if info}
		{#if renaming}
			<form class="ruled" onsubmit={rename} data-testid="account-rename-form">
				<Row label="Username" for="account-username" error={renameError}>
					<TextField
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={USERNAME_MAX}
						bind:value={name}
						width={ENTRY_WIDTH}
						data-testid="account-username-input"
					/>
					{#snippet end()}
						<Button onclick={() => (renaming = false)}>Cancel</Button>
						<Button
							type="submit"
							variant="primary"
							busy={renameBusy}
							data-testid="account-rename-save">Save</Button
						>
					{/snippet}
				</Row>
			</form>
		{:else}
			<Row label="Username">
				<span data-testid="account-username">{info.username}</span>
				{#snippet end()}
					<Button onclick={startRename} data-testid="account-rename">Rename</Button>
				{/snippet}
			</Row>
		{/if}
		{#if changing}
			<form class="ruled" onsubmit={changePassword} data-testid="account-password-form">
				<Row label="Password" top error={refusedAt('form')} errorTestid="account-password-error">
					<div class="fields">
						<Field
							label="Current password"
							for="account-current"
							error={refusedAt('current')}
							errorTestid="account-password-error"
						>
							<TextField
								type="password"
								autocomplete="current-password"
								maxlength={PASSWORD_MAX}
								bind:value={current}
								data-testid="account-current"
							/>
						</Field>
						<Field
							label="New password"
							for="account-new"
							note="Minimum length: 8 characters · On save: Other browsers are signed out"
							error={refusedAt('next')}
							errorTestid="account-password-error"
						>
							<TextField
								type="password"
								autocomplete="new-password"
								maxlength={PASSWORD_MAX}
								bind:value={next}
								data-testid="account-new"
							/>
						</Field>
						<Field
							label="Confirm new password"
							for="account-confirm"
							error={refusedAt('confirm')}
							errorTestid="account-password-error"
						>
							<TextField
								type="password"
								autocomplete="new-password"
								maxlength={PASSWORD_MAX}
								bind:value={confirm}
								data-testid="account-confirm"
							/>
						</Field>
					</div>
				</Row>
				<CardFoot>
					{#snippet actions()}
						<Button onclick={closePassword}>Cancel</Button>
						<Button
							type="submit"
							variant="primary"
							busy={passwordBusy}
							data-testid="account-password-save">Change password</Button
						>
					{/snippet}
				</CardFoot>
			</form>
		{:else}
			<Row label="Password">
				<span data-testid="account-password-changed">
					Changed: {formatWhen(info.password_changed_at)}
				</span>
				{#snippet end()}
					<Button onclick={() => (changing = true)} data-testid="account-password"
						>Change password</Button
					>
				{/snippet}
			</Row>
		{/if}
	{:else}
		<Notice plain tone="loading" message="Loading…" />
	{/if}
</Card>

<style>
	.fields {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		max-width: 420px;
	}
	/* A row in a form is the first in it, so the rule above it is the form's. */
	.ruled {
		border-top: 1px solid var(--line);
	}
</style>
