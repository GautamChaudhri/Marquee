<script lang="ts">
	/** The Settings page's Notifications tab: where messages go (a general webhook),
	 *  which events send one, and a preview of the message of the event last touched, in the
	 *  words the API sends. The switches wait for Save; a destination saves on its own. */
	import { onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { NotificationEvent, NotificationEvents, NotificationsInfo } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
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

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let info = $state<NotificationsInfo | null>(null);
	let form = $state<NotificationEvents | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let previewed = $state<NotificationEvent>('lost_connection');
	let cardsDirty = $state<Record<string, boolean>>({ webhook: false });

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
	<div class="events">
		{#each rows as row (row.key)}
			{#if form}
				<div
					class="event-row"
					class:on={previewed === row.key}
					onfocusin={() => (previewed = row.key)}
				>
					<button
						type="button"
						class="event"
						aria-pressed={previewed === row.key}
						onclick={() => (previewed = row.key)}
						data-testid="event-{row.key}-preview"
					>
						<span id="event-{row.key}-name">{row.label}</span>
						{#if row.note}<span class="note">{row.note}</span>{/if}
					</button>
					<span onclick={() => (previewed = row.key)} role="presentation">
						<Switch
							bind:checked={form[row.key]}
							label={form[row.key] ? 'On' : 'Off'}
							labelledby="event-{row.key}-name"
							testid="event-{row.key}"
						/>
					</span>
				</div>
			{/if}
		{/each}
	</div>
{/snippet}

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !info || !form}
	<Notice tone="loading" message="Loading…" />
{:else}
	{#each info.targets as target (target.kind)}
		<DestinationCard
			{target}
			bind:dirty={cardsDirty[target.kind]}
			onChanged={(next) => apply(next, true)}
		/>
	{/each}

	<Card labelledby="problems">
		<CardHead title="Problems" id="problems" />
		{@render eventRows(PROBLEM_ROWS)}
		<CardFoot>Recovery messages: Connections, worker</CardFoot>
	</Card>

	<Card labelledby="activity">
		<CardHead title="Activity" id="activity" />
		{@render eventRows(ACTIVITY_ROWS)}
	</Card>

	<Card labelledby="preview" pad="even">
		<CardHead title="Preview" id="preview">
			<span data-testid="preview-event">{eventLabel(previewed)}</span>
		</CardHead>
		{#if sample}
			<div class="message {sample.tone}" data-testid="preview">
				<p class="message-title" data-testid="preview-title">{sample.title}</p>
				<p class="message-body" data-testid="preview-body">{sample.body}</p>
			</div>
		{/if}
	</Card>
	<SaveFooter dirty={switchesDirty} {saving} onSave={save} onRevert={revert} />
{/if}

<style>
	.event-row {
		display: flex;
		align-items: center;
		gap: var(--space-16);
		position: relative;
		isolation: isolate;
		min-height: var(--row-h);
		border-top: 1px solid var(--line);
	}
	/* The fill of the event being previewed, and of one under the pointer, reaches past the words on both sides, so they
	   and the rules stay on the card's own edges. */
	.event-row.on::before,
	.event-row:has(.event:hover)::before {
		content: '';
		position: absolute;
		inset: 0 calc(-1 * var(--space-12));
		z-index: -1;
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.event-row.on::before {
		background: var(--switched-bg);
	}
	.event {
		flex: 1;
		align-self: stretch;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		justify-content: center;
		gap: 1px;
		min-width: 0;
		padding: var(--space-6) 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--text);
		font: inherit;
		font-size: var(--fs-control);
		text-align: left;
		cursor: pointer;
	}
	.note {
		color: var(--faint);
		font-size: var(--fs-note);
	}
	/* The quiet tone falls short of 4.5:1 on the soft gold. */
	.on .note {
		color: var(--muted-strong);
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
