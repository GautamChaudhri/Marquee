<script lang="ts">
	import { enhance } from '$app/forms';
	import type { ActionData } from './$types';

	let { form }: { form: ActionData } = $props();
	let busy = $state(false);
	// Cleared after a refused attempt; the username stays.
	let password = $state('');
</script>

<svelte:head>
	<title>Sign in · Marquee</title>
</svelte:head>

<main class="signin">
	<form
		method="POST"
		class="card mq-rise"
		use:enhance={() => {
			busy = true;
			return async ({ result, update }) => {
				await update();
				busy = false;
				if (result.type === 'failure') password = '';
			};
		}}
	>
		<h1>Marquee</h1>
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
			autocomplete="current-password"
			maxlength="256"
			bind:value={password}
			required
		/>
		{#if form?.message}<p class="message bad" role="alert">{form.message}</p>{/if}
		<button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
	</form>
</main>

<style>
	.signin {
		min-height: 100vh;
		display: grid;
		place-items: center;
		padding: 16px;
	}
	.card {
		width: 100%;
		max-width: 360px;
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
		font-size: 20px;
		font-weight: 700;
		color: var(--gold-copy);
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
