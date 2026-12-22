<script lang="ts">
	/** Settings: this installation's own behaviour (logging, the GPU process), connections
	 *  to outside services, what runs by itself, the engine's values, backups and storage,
	 *  and what this installation is. The tab is
	 *  in the address (`?tab=`), so a link opens it; edits not saved are asked about before a
	 *  tab change or leaving the page loses them. */
	import { beforeNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import AutomationTab from '#lib/features/settings/AutomationTab.svelte';
	import BackupsTab from '#lib/features/settings/BackupsTab.svelte';
	import ConnectionsTab from '#lib/features/settings/ConnectionsTab.svelte';
	import EngineTab from '#lib/features/settings/EngineTab.svelte';
	import GeneralTab from '#lib/features/settings/GeneralTab.svelte';
	import NotificationsTab from '#lib/features/settings/NotificationsTab.svelte';
	import { TABS, tabFromParam, type SettingsTab } from '#lib/features/settings/settings.ts';
	import SystemTab from '#lib/features/settings/SystemTab.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Tabs from '#lib/ui/Tabs.svelte';

	const active = $derived(tabFromParam(page.url.searchParams.get('tab')));
	let dirty = $state(false);
	/** Where to go once the owner agrees to lose the edits; null while nothing is asked. */
	let pending = $state<string | null>(null);

	function hrefFor(tab: SettingsTab): string {
		return `/settings?tab=${tab}`;
	}

	function choose(tab: SettingsTab) {
		if (tab === active) return;
		void goto(hrefFor(tab), { replace: true, reset: false });
	}

	beforeNavigate((navigation) => {
		if (!dirty || pending !== null) return;
		if (navigation.type === 'leave') {
			// Closing or reloading the page: only the browser's own question can ask.
			navigation.cancel();
			return;
		}
		const to = navigation.to?.url;
		if (!to) return;
		navigation.cancel();
		pending = `${to.pathname}${to.search}`;
	});

	async function discard() {
		const target = pending;
		dirty = false;
		pending = null;
		if (target) await goto(target, { replace: target.startsWith('/settings') });
	}
</script>

<svelte:head><title>Settings · Marquee</title></svelte:head>

<h1 class="sr-only">Settings</h1>

<div class="tabs">
	<Tabs
		tabs={TABS.map((tab) => ({ key: tab.key, label: tab.label }))}
		{active}
		label="Settings"
		idPrefix="settings"
		onChange={choose}
	/>
</div>

<div
	class="panel"
	role="tabpanel"
	id="settings-panel-{active}"
	aria-labelledby="settings-tab-{active}"
	data-testid="settings-{active}"
>
	{#if active === 'general'}
		<GeneralTab bind:dirty />
	{:else if active === 'connections'}
		<ConnectionsTab bind:dirty />
	{:else if active === 'automation'}
		<AutomationTab bind:dirty />
	{:else if active === 'engine'}
		<EngineTab bind:dirty />
	{:else if active === 'notifications'}
		<NotificationsTab bind:dirty />
	{:else if active === 'backups'}
		<BackupsTab bind:dirty />
	{:else}
		<SystemTab />
	{/if}
</div>

<ConfirmDialog
	open={pending !== null}
	title="Discard changes?"
	message="Unsaved changes will be lost."
	confirmLabel="Discard"
	cancelLabel="Keep editing"
	tone="bad"
	onConfirm={discard}
	onCancel={() => (pending = null)}
/>

<style>
	.tabs {
		margin-bottom: 18px;
	}
	/* Forms keep their width on a wide window, so a label and its value stay together. */
	.panel {
		display: flex;
		flex-direction: column;
		gap: 14px;
		max-width: 1100px;
	}
</style>
