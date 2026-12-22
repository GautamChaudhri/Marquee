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
	import { PASSWORD_MAX, passwordProblem, USERNAME_MAX, usernameProblem } from './account.ts';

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
	let passwordError = $state<string | null>(null);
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
		passwordError = null;
	}

	async function changePassword(event: SubmitEvent) {
		event.preventDefault();
		passwordError = current
			? passwordProblem(next, confirm, info?.username)
			: 'Current password: required.';
		if (passwordError) return;
		passwordBusy = true;
		const result = await call(
			api.PUT('/api/account/password', {
				body: { current_password: current, new_password: next }
			})
		);
		passwordBusy = false;
		if (!result.ok) {
			passwordError = result.message;
			current = '';
			return;
		}
		closePassword();
		await load();
		toast(`Password: Changed · Sessions signed out: ${result.data.signed_out}`, 'good');
	}

	onMount(() => {
		void load();
	});
</script>

<section class="st-card" aria-labelledby="account" data-testid="account-card">
	<div class="st-head"><h2 id="account">Account</h2></div>
	{#if loadError}
		<div class="st-row">
			<span class="st-label">Account</span>
			<span class="st-value st-note bad" role="alert">Failed to load: {loadError}</span>
			<span class="st-end"><Button onclick={load}>Try again</Button></span>
		</div>
	{:else if info}
		{#if renaming}
			<form class="st-row" onsubmit={rename} data-testid="account-rename-form">
				<label class="st-label" for="account-username">Username</label>
				<div class="st-value">
					<input
						id="account-username"
						class="control entry"
						type="text"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={USERNAME_MAX}
						bind:value={name}
						aria-invalid={renameError !== null}
						aria-describedby={renameError ? 'account-username-error' : undefined}
						data-testid="account-username-input"
					/>
					{#if renameError}
						<p class="st-note bad line" id="account-username-error" role="alert">
							{renameError}
						</p>
					{/if}
				</div>
				<span class="st-end">
					<Button
						type="submit"
						variant="primary"
						busy={renameBusy}
						data-testid="account-rename-save"
					>
						Save
					</Button>
					<Button onclick={() => (renaming = false)}>Cancel</Button>
				</span>
			</form>
		{:else}
			<div class="st-row">
				<span class="st-label">Username</span>
				<span class="st-value" data-testid="account-username">{info.username}</span>
				<span class="st-end">
					<Button onclick={startRename} data-testid="account-rename">Rename</Button>
				</span>
			</div>
		{/if}
		{#if changing}
			<form class="st-row password" onsubmit={changePassword} data-testid="account-password-form">
				<span class="st-label">Password</span>
				<div class="st-value fields">
					<label for="account-current">Current password</label>
					<input
						id="account-current"
						class="control entry"
						type="password"
						autocomplete="current-password"
						maxlength={PASSWORD_MAX}
						bind:value={current}
						data-testid="account-current"
					/>
					<label for="account-new">New password</label>
					<input
						id="account-new"
						class="control entry"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						bind:value={next}
						aria-describedby="account-new-note"
						data-testid="account-new"
					/>
					<label for="account-confirm">Confirm new password</label>
					<input
						id="account-confirm"
						class="control entry"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						bind:value={confirm}
						data-testid="account-confirm"
					/>
					{#if passwordError}
						<p class="st-note bad line" role="alert" data-testid="account-password-error">
							{passwordError}
						</p>
					{:else}
						<p class="st-note line" id="account-new-note">
							Password: 8 characters minimum. Other browsers are signed out.
						</p>
					{/if}
				</div>
				<span class="st-end">
					<Button
						type="submit"
						variant="primary"
						busy={passwordBusy}
						data-testid="account-password-save"
					>
						Change password
					</Button>
					<Button onclick={closePassword}>Cancel</Button>
				</span>
			</form>
		{:else}
			<div class="st-row">
				<span class="st-label">Password</span>
				<span class="st-value" data-testid="account-password-changed">
					Changed: {formatWhen(info.password_changed_at)}
				</span>
				<span class="st-end">
					<Button onclick={() => (changing = true)} data-testid="account-password">
						Change password
					</Button>
				</span>
			</div>
		{/if}
	{:else}
		<div class="st-row">
			<span class="st-label">Account</span>
			<span class="st-value st-note">Loading…</span>
		</div>
	{/if}
</section>

<style>
	.entry {
		width: 100%;
		max-width: 320px;
	}
	.line {
		margin: 8px 0 0;
	}
	.fields {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.fields label {
		color: var(--muted);
		font-size: 12.5px;
	}
	.fields label:not(:first-child) {
		margin-top: 4px;
	}
	.password {
		align-items: start;
	}
</style>
