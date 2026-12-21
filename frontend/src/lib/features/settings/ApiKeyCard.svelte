<script lang="ts">
	/** The General tab's API key card: the key masked to its last four characters, Show and
	 *  Copy (each fetches the key from the API when asked, and only then), and Regenerate.
	 *  The key is for scripts, sent in a header; browsers sign in with the account.
	 *
	 *  The key lives only in this component's state while it is on screen: never in page
	 *  data, a load function, or the browser's storage. Copy works on plain http too, where
	 *  the clipboard API does not exist: it falls back to copying a selection, and when that
	 *  fails as well it shows the key selected for the owner to copy.
	 *
	 *  While developer mode is on the card shows no key and offers nothing: whoever reaches
	 *  the page then needs no sign-in, and the key must not be one click away. */
	import { api, call } from '#lib/api/client.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import { copyText, maskedKey } from './apiKey.ts';

	let { hint: storedHint, hidden = false }: { hint: string; hidden?: boolean } = $props();

	let key = $state<string | null>(null);
	let revealed = $state(false);
	let loading = $state(false);
	let confirming = $state(false);
	let regenerating = $state(false);
	let field = $state<HTMLInputElement | null>(null);
	let hint = $state<string | null>(null);

	const shownHint = $derived(hint ?? storedHint);
	const shown = $derived(revealed && key !== null ? key : maskedKey(shownHint));

	async function fetchKey(): Promise<string | null> {
		if (key !== null) return key;
		loading = true;
		const result = await call(api.GET('/api/auth/api-key'));
		loading = false;
		if (!result.ok) {
			toast(`API key not read: ${result.message}`, 'bad');
			return null;
		}
		key = result.data.key;
		return key;
	}

	async function toggle() {
		if (revealed) {
			revealed = false;
			return;
		}
		if ((await fetchKey()) !== null) revealed = true;
	}

	async function copy() {
		const value = await fetchKey();
		if (value === null) return;
		if (await copyText(value)) {
			toast('API key: Copied', 'good');
			return;
		}
		// Neither way of copying worked: show the key, selected, for the owner to copy.
		revealed = true;
		queueMicrotask(() => {
			field?.focus();
			field?.select();
		});
		toast('Copy unavailable: the key is shown and selected.', 'bad');
	}

	async function regenerate() {
		regenerating = true;
		const result = await call(api.POST('/api/auth/api-key/regenerate'));
		regenerating = false;
		confirming = false;
		if (!result.ok) {
			toast(`Not regenerated: ${result.message}`, 'bad');
			return;
		}
		key = result.data.key;
		hint = key.length > 8 ? key.slice(-4) : '';
		revealed = true;
		toast('API key: Regenerated', 'good');
	}
</script>

<section class="st-card" aria-labelledby="api-key" data-testid="api-key-card">
	<div class="st-head"><h2 id="api-key">API key</h2></div>
	{#if hidden}
		<div class="st-row">
			<span class="st-label">Key</span>
			<span class="st-value" data-testid="api-key-hidden">Hidden while developer mode is on.</span>
		</div>
	{:else}
		<div class="st-row">
			<label class="st-label" for="api-key-value">Key</label>
			<div class="st-value">
				<input
					id="api-key-value"
					class="control st-mono key"
					type="text"
					readonly
					spellcheck="false"
					autocomplete="off"
					value={shown}
					bind:this={field}
					aria-describedby="api-key-line"
					data-testid="api-key-value"
				/>
				<p class="st-note line" id="api-key-line">
					Scripts send it as Authorization: Bearer or X-Api-Key.
				</p>
			</div>
			<span class="st-end">
				<Button busy={loading && !revealed} onclick={toggle} data-testid="api-key-show">
					{revealed ? 'Hide' : 'Show'}
				</Button>
				<Button onclick={copy} data-testid="api-key-copy">Copy</Button>
				<Button
					variant="danger"
					onclick={() => (confirming = true)}
					data-testid="api-key-regenerate"
				>
					Regenerate
				</Button>
			</span>
		</div>
	{/if}
</section>

<ConfirmDialog
	open={confirming}
	title="Regenerate the API key?"
	message="Scripts using the old key stop working. Other browsers are signed out."
	confirmLabel="Regenerate"
	tone="bad"
	busy={regenerating}
	onConfirm={regenerate}
	onCancel={() => (confirming = false)}
/>

<style>
	.key {
		width: 100%;
		max-width: 460px;
		letter-spacing: 0.02em;
	}
	.line {
		margin: 8px 0 0;
	}
</style>
