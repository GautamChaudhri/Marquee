<script lang="ts">
	import { enhance } from '$app/forms';
	import { api, call } from '#lib/api/client.ts';
	import type { SetupState } from '#lib/api/types.ts';
	import type { ActionData, PageData } from './$types';

	let { data, form }: { data: PageData; form: ActionData } = $props();
	let busy = $state(false);
	let setupState = $state<SetupState | null>(null);
	let message = $state<string | null>(null);

	const keyNeeded = $derived(data.keyNeeded || (form?.keyNeeded ?? false));
	const MISSING: Record<string, string> = {
		account: 'Account',
		radarr: 'Radarr connection',
		library_folders: 'Library folders',
		tmdb: 'TMDB connection'
	};

	async function readState() {
		const result = await call(api.GET('/api/setup/state'));
		if (result.ok) setupState = result.data;
		else message = result.message;
	}

	async function finish() {
		busy = true;
		const result = await call(api.POST('/api/setup/complete'));
		busy = false;
		if (result.ok) window.location.assign('/');
		else message = result.message;
	}

	// Once the account exists (made here, the page stays mounted), read what setup lacks.
	$effect(() => {
		if (data.accountExists) void readState();
	});
</script>

<svelte:head>
	<title>Setup · Marquee</title>
</svelte:head>

<main class="setup">
	{#if !data.accountExists}
		<form
			method="POST"
			action="?/account"
			class="card mq-rise"
			use:enhance={() => {
				busy = true;
				return async ({ update }) => {
					await update({ reset: false });
					busy = false;
				};
			}}
		>
			<h1>Administrator account</h1>
			<label for="username">Username</label>
			<input
				id="username"
				name="username"
				type="text"
				autocomplete="username"
				autocapitalize="none"
				spellcheck="false"
				maxlength="64"
				value={form?.username ?? ''}
				required
			/>
			<label for="password">Password</label>
			<input
				id="password"
				name="password"
				type="password"
				autocomplete="new-password"
				maxlength="256"
				aria-describedby="password-note"
				required
			/>
			<label for="confirm">Confirm password</label>
			<input
				id="confirm"
				name="confirm"
				type="password"
				autocomplete="new-password"
				maxlength="256"
				required
			/>
			<p class="note" id="password-note">Password: 8 characters minimum.</p>
			{#if keyNeeded}
				<label for="key">API key</label>
				<input id="key" name="key" type="password" autocomplete="off" required />
			{/if}
			{#if form?.message}
				<p class="message bad" role="alert">{form.message}</p>
			{/if}
			{#if form?.exists}
				<a href="/signin">Sign in</a>
			{:else}
				<button type="submit" disabled={busy}>Create account</button>
			{/if}
		</form>
	{:else}
		<section class="card">
			<h1>Setup</h1>
			{#if setupState}
				<p class="note">
					Missing: {setupState.missing.length
						? setupState.missing.map((item: string) => MISSING[item] ?? item).join(', ')
						: 'None'}
				</p>
				<button type="button" disabled={busy || setupState.missing.length > 0} onclick={finish}>
					Open Marquee
				</button>
			{/if}
			{#if message}<p class="message bad" role="alert">{message}</p>{/if}
		</section>
	{/if}
</main>

<style>
	.setup {
		min-height: 100vh;
		display: grid;
		place-items: center;
		padding: 16px;
	}
	.card {
		width: 100%;
		max-width: 380px;
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 24px;
		background: var(--panel);
		border: 1px solid var(--line2);
		border-radius: var(--radius);
		box-shadow: 0 24px 60px var(--shadow);
	}
	h1 {
		margin: 0 0 4px;
		font-size: 18px;
		font-weight: 650;
	}
	label {
		font-size: 12.5px;
		color: var(--muted);
	}
	input {
		padding: 9px 11px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--line2);
		background: var(--ink2);
		color: var(--text);
		font: inherit;
	}
	.note {
		margin: 0;
		color: var(--muted);
		font-size: 12.5px;
	}
	button {
		margin-top: 4px;
		padding: 9px 16px;
		border-radius: var(--radius-sm);
		border: 1px solid var(--gold-deep);
		background: linear-gradient(180deg, var(--gold), var(--gold-deep));
		color: var(--on-gold);
		font-weight: 600;
	}
	button:disabled {
		opacity: 0.6;
		cursor: progress;
	}
	.message {
		margin: 0;
		font-size: 13px;
	}
	.bad {
		color: var(--bad);
	}
</style>
