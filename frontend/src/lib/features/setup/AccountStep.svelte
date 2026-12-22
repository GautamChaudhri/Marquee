<script lang="ts">
	/** Step 1: the administrator account. The form posts to the page's own `account` action,
	 *  which makes the account and keeps the session it answers, so the visitor is signed in.
	 *  On an installation set up before accounts existed it also asks for the API key, unless
	 *  a session already proves ownership. Once the account exists the step shows its name. */
	import { enhance } from '$app/forms';
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import { PASSWORD_MAX, USERNAME_MAX } from '#lib/features/settings/account.ts';
	import StepFooter from './StepFooter.svelte';

	type Refusal = { message: string; username: string; keyNeeded: boolean; exists: boolean };

	let {
		accountExists,
		keyNeeded = false,
		refusal = null,
		onBack = null,
		onNext
	}: {
		accountExists: boolean;
		keyNeeded?: boolean;
		/** The action's last answer, when it refused. */
		refusal?: Refusal | null;
		onBack?: (() => void) | null;
		onNext: () => void;
	} = $props();

	let busy = $state(false);
	let password = $state('');
	let confirm = $state('');
	let username = $state<string | null>(null);

	const askKey = $derived(keyNeeded || (refusal?.keyNeeded ?? false));

	onMount(() => {
		if (!accountExists) return;
		void (async () => {
			const result = await call(api.GET('/api/account'));
			if (result.ok) username = result.data.username;
		})();
	});
</script>

{#if accountExists}
	<section class="st-card" aria-labelledby="account-head">
		<div class="st-head"><h2 id="account-head">Administrator account</h2></div>
		<div class="st-row">
			<span class="st-label">Username</span>
			<span class="st-value" data-testid="setup-username">{username ?? '…'}</span>
			<span></span>
		</div>
	</section>
	<StepFooter label="Continue" {onBack} {onNext} />
{:else}
	<form
		method="POST"
		action="?step=account&/account"
		class="account"
		use:enhance={() => {
			busy = true;
			return async ({ result, update }) => {
				await update({ reset: false });
				busy = false;
				if (result.type === 'failure') password = confirm = '';
			};
		}}
	>
		<section class="st-card" aria-labelledby="account-head">
			<div class="st-head"><h2 id="account-head">Administrator account</h2></div>
			<div class="fields">
				<label class="field" for="username"
					>Username
					<input
						id="username"
						name="username"
						class="control"
						type="text"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={USERNAME_MAX}
						value={refusal?.username ?? ''}
						required
					/>
				</label>
				<label class="field" for="password"
					>Password
					<input
						id="password"
						name="password"
						class="control"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						aria-describedby="password-note"
						bind:value={password}
						required
					/>
				</label>
				<label class="field" for="confirm"
					>Confirm password
					<input
						id="confirm"
						name="confirm"
						class="control"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						bind:value={confirm}
						required
					/>
				</label>
				<p class="st-note" id="password-note">Password: 8 characters minimum.</p>
				{#if askKey}
					<label class="field" for="key"
						>API key
						<input
							id="key"
							name="key"
							class="control"
							type="password"
							autocomplete="off"
							aria-describedby="key-note"
							required
						/>
					</label>
					<p class="st-note" id="key-note">
						Shown by: docker compose exec marquee marquee api-key show
					</p>
				{/if}
				{#if refusal?.message}
					<p class="refused" role="alert">{refusal.message}</p>
				{/if}
			</div>
		</section>
		<StepFooter label="Create account" type="submit" {busy} {onBack} testid="setup-create" />
	</form>
{/if}

<style>
	.account {
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	.fields {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 12px 0 14px;
		border-top: 1px solid var(--line);
	}
	.fields > * {
		max-width: 360px;
	}
	.field {
		font-size: 12.5px;
	}
	.control {
		min-height: 36px;
		font-size: 14px;
		background: var(--ink2);
	}
	.st-note {
		margin: -4px 0 0;
	}
	.refused {
		margin: 0;
		color: var(--bad);
		font-size: 13px;
	}
</style>
