<script lang="ts">
	/** The General tab's developer mode card: the switch in its header, and what the mode
	 *  means right now. Turning it on asks first and needs this browser's session; turning it
	 *  off does not ask. A browser with no session is then sent to sign-in (its next request
	 *  answers 401). */
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettingsInfo } from '#lib/api/types.ts';
	import { developerMode, refreshAccess } from '#lib/stores/access.ts';
	import { toast } from '#lib/stores/toast.ts';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Switch from '#lib/ui/Switch.svelte';

	let { onsaved }: { onsaved?: (info: AppSettingsInfo) => void } = $props();

	// What the switch shows: the mode, or on while the question is open.
	let shown = $derived($developerMode);
	let confirming = $state(false);
	let busy = $state(false);

	async function save(on: boolean) {
		busy = true;
		const result = await call(api.PUT('/api/settings', { body: { developer_mode: on } }));
		busy = false;
		confirming = false;
		if (!result.ok) {
			shown = $developerMode;
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		developerMode.set(result.data.values.developer_mode);
		shown = result.data.values.developer_mode;
		onsaved?.(result.data);
		toast(on ? 'Developer mode: On' : 'Developer mode: Off', 'good');
		if (!on) await refreshAccess();
	}

	function toggle(next: boolean) {
		if (next) confirming = true;
		else void save(false);
	}

	function cancel() {
		confirming = false;
		shown = $developerMode;
	}
</script>

<section class="st-card" aria-labelledby="developer-mode" data-testid="developer-card">
	<div class="st-head">
		<h2 id="developer-mode">Developer mode</h2>
		<span class="st-end">
			<Switch
				bind:checked={shown}
				label={shown ? 'On' : 'Off'}
				testid="developer-switch"
				disabled={busy}
				onchange={toggle}
			/>
		</span>
	</div>
	{#if $developerMode}
		<p class="warning" data-testid="developer-warning">
			<span class="mark" aria-hidden="true"></span>Developer mode: authentication is off.
		</p>
	{/if}
	<div class="st-row">
		<span class="st-label">API key</span>
		<span class="st-value" data-testid="developer-key">
			{$developerMode ? 'Not required' : 'Required'}
		</span>
	</div>
	<div class="st-row">
		<span class="st-label">API pages</span>
		<span class="st-value" data-testid="developer-docs">
			{$developerMode ? '/docs on the API port' : 'Not served'}
		</span>
	</div>
</section>

<ConfirmDialog
	open={confirming}
	title="Turn on developer mode?"
	message="Anyone who can reach this address can use Marquee, including writing posters into the library."
	confirmLabel="Turn on"
	tone="bad"
	{busy}
	onConfirm={() => save(true)}
	onCancel={cancel}
/>

<style>
	.warning {
		display: flex;
		align-items: center;
		gap: 8px;
		margin: 0 0 8px;
		color: var(--bad);
		font-size: 13px;
		font-weight: 550;
	}
	.mark {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--bad);
		flex: none;
	}
</style>
