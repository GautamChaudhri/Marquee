<script lang="ts">
	/** The General tab's developer mode card: the switch in its header, and what the mode
	 *  means right now. Turning it on asks first and needs this browser's session; turning it
	 *  off does not ask. A browser with no session is then sent to sign-in (its next request
	 *  answers 401). */
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettingsInfo } from '#lib/api/types.ts';
	import { developerMode, refreshAccess } from '#lib/stores/access.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Status from '#lib/ui/Status.svelte';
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

<Card labelledby="developer-mode" testid="developer-card">
	<CardHead title="Developer mode" id="developer-mode">
		{#if $developerMode}
			<Status tone="bad" label="Authentication: Off" testid="developer-warning" />
		{/if}
		{#snippet actions()}
			<Switch
				bind:checked={shown}
				label={shown ? 'On' : 'Off'}
				labelledby="developer-mode"
				testid="developer-switch"
				disabled={busy}
				onchange={toggle}
			/>
		{/snippet}
	</CardHead>
	<Row label="API key for scripts">
		<span data-testid="developer-key">{$developerMode ? 'Not required' : 'Required'}</span>
	</Row>
	<Row label="API documentation">
		<span data-testid="developer-docs">{$developerMode ? '/docs on the API port' : 'Off'}</span>
	</Row>
</Card>

<ConfirmDialog
	open={confirming}
	title="Turn on developer mode?"
	message="Anyone who can reach this address can use Marquee and write posters to the library."
	confirmLabel="Turn on"
	tone="bad"
	{busy}
	onConfirm={() => save(true)}
	onCancel={cancel}
/>
