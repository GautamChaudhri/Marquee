<script lang="ts">
	/** Step 1: the administrator account. The form posts to the page's own `account` action,
	 *  which makes the account and keeps the session it answers, so the visitor is signed in.
	 *  On an installation set up before accounts existed it also asks for the API key, unless
	 *  a session already proves ownership. Once the account exists the step shows its name. */
	import { enhance } from '$app/forms';
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import { PASSWORD_MAX, USERNAME_MAX } from '#lib/features/settings/account.ts';
	import Field from '#lib/ui/Field.svelte';
	import TextField from '#lib/ui/TextField.svelte';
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
				<Field for="username" label="Username" large>
					<TextField
						size="lg"
						name="username"
						type="text"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={USERNAME_MAX}
						value={refusal?.username ?? ''}
						required
					/>
				</Field>
				<Field for="password" label="Password" large>
					<TextField
						size="lg"
						name="password"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						aria-describedby="password-note"
						bind:value={password}
						required
					/>
				</Field>
				<Field for="confirm" label="Confirm password" large>
					<TextField
						size="lg"
						name="confirm"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
						bind:value={confirm}
						required
					/>
				</Field>
				<p class="st-note" id="password-note">Password: 8 characters minimum.</p>
				{#if askKey}
					<Field for="key" label="API key" large>
						<TextField
							size="lg"
							name="key"
							type="password"
							autocomplete="off"
							aria-describedby="key-note"
							required
						/>
					</Field>
					<p class="st-note" id="key-note">Where to find it: the README, under Security.</p>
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
	.fields > :global(*) {
		max-width: 360px;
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
