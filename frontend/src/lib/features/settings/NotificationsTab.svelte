<script lang="ts">
	/** The Settings page's Notifications tab: where messages go (Discord, a general webhook),
	 *  which events send one, and a preview of the message of the event last touched, in the
	 *  words the API sends. The switches wait for Save; a destination saves on its own. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { NotificationEvent, NotificationEvents, NotificationsInfo } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import DestinationCard from './DestinationCard.svelte';
	import {
		ACTIVITY_ROWS,
		eventChanges,
		eventLabel,
		PROBLEM_ROWS,
		type EventRow
	} from './notify.ts';
	import SaveFooter from './SaveFooter.svelte';
	import './settings-rows.css';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let info = $state<NotificationsInfo | null>(null);
	let form = $state<NotificationEvents | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let previewed = $state<NotificationEvent>('lost_connection');
	let cardsDirty = $state<Record<string, boolean>>({ discord: false, webhook: false });

	const update = $derived(info && form ? eventChanges(info.events, form) : {});
	const switchesDirty = $derived(Object.keys(update).length > 0);
	$effect(() => {
		dirty = switchesDirty || Object.values(cardsDirty).some(Boolean);
	});

	function apply(next: NotificationsInfo, keepSwitches = false) {
		info = next;
		if (!keepSwitches || form === null) form = { ...next.events };
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/notifications'));
		if (result.ok) apply(result.data);
		else error = result.message;
	}

	async function save() {
		saving = true;
		const result = await call(api.PUT('/api/notifications/events', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		apply(result.data);
		toast('Saved', 'good');
	}

	function revert() {
		if (info) form = { ...info.events };
	}

	const sample = $derived(info?.samples[previewed] ?? null);

	onMount(() => {
		void load();
	});
</script>

{#snippet eventRows(rows: readonly EventRow[])}
	{#each rows as row (row.key)}
		{#if form}
			<div class="st-row st-compact event-row">
				<button
					type="button"
					class="event"
					class:on={previewed === row.key}
					aria-pressed={previewed === row.key}
					onclick={() => (previewed = row.key)}
					data-testid="event-{row.key}-preview"
				>
					<span class="event-name">{row.label}</span>
					{#if row.note}<span class="st-note">{row.note}</span>{/if}
				</button>
				<span class="st-end" onclick={() => (previewed = row.key)} role="presentation">
					<Switch
						bind:checked={form[row.key]}
						label={form[row.key] ? 'On' : 'Off'}
						testid="event-{row.key}"
					/>
				</span>
			</div>
		{/if}
	{/each}
{/snippet}

{#if error}
	<Notice tone="bad" message="The notification settings could not be loaded. {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !info || !form}
	<Notice tone="loading" message="Loading the notification settings…" />
{:else}
	<div class="st-cards">
		{#each info.targets as target (target.kind)}
			<DestinationCard
				{target}
				bind:dirty={cardsDirty[target.kind]}
				onChanged={(next) => apply(next, true)}
			/>
		{/each}

		<section class="st-card" aria-labelledby="problems">
			<div class="st-head"><h3 id="problems">Problems</h3></div>
			{@render eventRows(PROBLEM_ROWS)}
			<p class="st-note foot-note">
				A second message reports recovery for connections and the worker.
			</p>
		</section>

		<section class="st-card" aria-labelledby="activity">
			<div class="st-head"><h3 id="activity">Activity</h3></div>
			{@render eventRows(ACTIVITY_ROWS)}
		</section>

		<section class="st-card" aria-labelledby="preview">
			<div class="st-head">
				<h3 id="preview">Preview</h3>
				<span class="st-note preview-name" data-testid="preview-event">{eventLabel(previewed)}</span
				>
			</div>
			{#if sample}
				<div class="message {sample.tone}" data-testid="preview">
					<p class="message-title" data-testid="preview-title">{sample.title}</p>
					<p class="message-body" data-testid="preview-body">{sample.body}</p>
				</div>
			{/if}
		</section>
	</div>
	<SaveFooter dirty={switchesDirty} {saving} onSave={save} onRevert={revert} />
{/if}

<style>
	.event-row {
		align-items: center;
	}
	.event {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 1px;
		grid-column: 1 / 3;
		padding: 2px 4px;
		margin: -2px -4px;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--text);
		font: inherit;
		font-size: 13px;
		text-align: left;
		cursor: pointer;
	}
	.event:hover .event-name,
	.event.on .event-name {
		color: var(--gold-copy);
	}
	.event:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 2px;
	}
	.foot-note {
		margin: 10px 0 0;
	}
	.preview-name {
		margin-left: auto;
	}
	.message {
		padding: 10px 14px;
		border-left: 3px solid var(--muted);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.message.problem {
		border-left-color: var(--bad);
	}
	.message.recovered {
		border-left-color: var(--good);
	}
	.message.info {
		border-left-color: var(--gold);
	}
	.message-title {
		margin: 0;
		font-weight: 600;
	}
	.message-body {
		margin: 2px 0 0;
		color: var(--muted);
	}
</style>
