<script lang="ts">
	/** The active text profile's name as a button that opens the text profile popup. With
	 *  `labelled` it reads "Text profile: <name>" (the Review page); without, only the name
	 *  (a settings row already labelled "Text profile"). A failed load leaves the button
	 *  without a name; opening it tries again, so nothing around it breaks. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { TextProfileList } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Icon from '#lib/ui/Icon.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import TextProfilePopup from './TextProfilePopup.svelte';
	import { activeOf } from './textProfiles.ts';

	let {
		labelled = false,
		onApplied
	}: {
		labelled?: boolean;
		/** Called after the active profile was applied to movies awaiting review. */
		onApplied?: () => void;
	} = $props();

	let list = $state<TextProfileList | null>(null);
	let error = $state<string | null>(null);
	let open = $state(false);

	const name = $derived(activeOf(list)?.name ?? null);

	async function load() {
		error = null;
		const result = await call(api.GET('/api/text-profiles'));
		if (result.ok) list = result.data;
		else error = result.message;
	}

	function openPopup() {
		open = true;
		if (!list) void load();
	}

	onMount(() => void load());
</script>

<Button
	onclick={openPopup}
	aria-haspopup="dialog"
	aria-label={!labelled && name ? `Text profile: ${name}` : undefined}
	data-testid="text-profile-button"
>
	{#if labelled}<span class="label">Text profile{name ? ':' : ''}</span>{/if}
	{#if name}<span class="name" data-testid="text-profile-name">{name}</span>{/if}
	{#if !labelled && !name}<span class="label">Text profile</span>{/if}
	<Icon name="chevron-down" size={14} />
</Button>

{#if open}
	{#if list}
		<TextProfilePopup
			{list}
			onList={(next) => (list = next)}
			onClose={() => (open = false)}
			{onApplied}
		/>
	{:else}
		<Modal label="Text profile" maxWidth="860px" onClose={() => (open = false)}>
			<ModalHead label="Text profile" onClose={() => (open = false)} />
			<div class="state">
				{#if error}
					<Notice tone="bad" message="Failed to load: {error}">
						{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
					</Notice>
				{:else}
					<Notice tone="loading" message="Loading…" />
				{/if}
			</div>
		</Modal>
	{/if}
{/if}

<style>
	.label {
		color: var(--muted);
	}
	.name {
		font-weight: 500;
	}
	.state {
		padding: 22px;
	}
</style>
