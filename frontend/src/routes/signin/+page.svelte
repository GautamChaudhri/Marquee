<script lang="ts">
	import { enhance } from '$app/forms';
	import MarqueeSign from '#lib/features/setup/MarqueeSign.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Field from '#lib/ui/Field.svelte';
	import TextField from '#lib/ui/TextField.svelte';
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
	<div class="stack">
		<MarqueeSign board="Sign in" size="small" />
		<Card pad="lg" as="div">
			<form
				method="POST"
				use:enhance={() => {
					busy = true;
					return async ({ result, update }) => {
						await update();
						busy = false;
						if (result.type === 'failure') password = '';
					};
				}}
			>
				<Field for="username" label="Username" large>
					<TextField
						size="lg"
						name="username"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						maxlength={64}
						value={form?.username ?? ''}
						required
					/>
				</Field>
				<Field for="password" label="Password" large>
					<TextField
						size="lg"
						name="password"
						type="password"
						autocomplete="current-password"
						maxlength={256}
						bind:value={password}
						required
					/>
				</Field>
				{#if form?.message}<p class="refused" role="alert">{form.message}</p>{/if}
				<Button type="submit" variant="primary" size="lg" wide {busy}>Sign in</Button>
			</form>
		</Card>
	</div>
</main>

<style>
	.signin {
		min-height: 100vh;
		display: grid;
		place-items: center;
		padding: var(--space-16);
	}
	.stack {
		width: 100%;
		max-width: 360px;
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	form {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.refused {
		margin: 0;
		color: var(--bad);
		font-size: var(--fs-control);
	}
</style>
