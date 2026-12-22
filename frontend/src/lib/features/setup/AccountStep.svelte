<script lang="ts">
	/** Step 1: the administrator account. The form posts to the page's own `account` action,
	 *  which makes the account and keeps the session it answers, so the visitor is signed in.
	 *  On an installation set up before accounts existed it also asks for the API key, unless
	 *  a session already proves ownership. Once the account exists the step shows its name. */
	import { enhance } from '$app/forms';
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import { PASSWORD_MAX, USERNAME_MAX } from '#lib/features/settings/account.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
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
	<Card labelledby="account-head">
		<CardHead title="Administrator account" id="account-head" />
		<Row label="Username"><span data-testid="setup-username">{username ?? '…'}</span></Row>
	</Card>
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
		<Card labelledby="account-head" pad="even">
			<CardHead title="Administrator account" id="account-head" />
			<div class="fields">
				<Field for="username" label="Username" large>
					<TextField
						size="lg"
						name="username"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={USERNAME_MAX}
						value={refusal?.username ?? ''}
						required
					/>
				</Field>
				<Field for="password" label="Password" note="Minimum length: 8 characters" large>
					<TextField
						size="lg"
						name="password"
						type="password"
						autocomplete="new-password"
						maxlength={PASSWORD_MAX}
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
				{#if askKey}
					<Field for="key" label="API key" note="Location: README, Security" large>
						<TextField size="lg" name="key" type="password" autocomplete="off" required />
					</Field>
				{/if}
				{#if refusal?.message}
					<Notice plain tone="bad" message={refusal.message} />
				{/if}
			</div>
		</Card>
		<StepFooter
			label="Create account"
			type="submit"
			size="lg"
			{busy}
			{onBack}
			testid="setup-create"
		/>
	</form>
{/if}

<style>
	.account {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.fields {
		display: flex;
		flex-direction: column;
		gap: 14px;
		max-width: 360px;
	}
</style>
