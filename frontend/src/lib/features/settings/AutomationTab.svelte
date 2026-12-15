<script lang="ts">
	/** The Settings page's Automation tab: what happens after a run, and the three schedules.
	 *  Edits wait for Save (one request with what changed); "Run now" acts at once. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type {
		AppSettings,
		AppSettingsInfo,
		ScheduleName,
		ScheduleState
	} from '#lib/api/types.ts';
	import { JobAction } from '#lib/features/jobs/jobAction.svelte.ts';
	import StateBadge from '#lib/features/jobs/StateBadge.svelte';
	import { formatWhen } from '#lib/format.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		AUTOMATION_KEYS,
		changes,
		intervalOptions,
		needsAllConfirm,
		POLICIES,
		POLICY_LABELS,
		POLICY_LINES,
		SCHEDULE_LABELS
	} from './settings.ts';
	import './settings-rows.css';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let stored = $state<AppSettings | null>(null);
	let form = $state<AppSettings | null>(null);
	let schedules = $state<ScheduleState[]>([]);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let confirmAll = $state(false);
	let confirmRetention = $state(false);

	const update = $derived(stored && form ? changes(stored, form, AUTOMATION_KEYS) : {});
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});

	function runAction(name: ScheduleName): JobAction {
		return new JobAction(
			() => call(api.POST('/api/schedules/{name}/run', { params: { path: { name } } })),
			SCHEDULE_LABELS[name],
			() => void refreshSchedules()
		);
	}
	const actions: Record<ScheduleName, JobAction> = {
		library_sync: runAction('library_sync'),
		db_backup: runAction('db_backup'),
		retention: runAction('retention')
	};

	function apply(info: AppSettingsInfo) {
		stored = info.values;
		form = { ...info.values };
		schedules = info.schedules;
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/settings'));
		if (result.ok) apply(result.data);
		else error = result.message;
	}

	/** After a job ends: its schedule's lines, without touching edits not yet saved. */
	async function refreshSchedules() {
		const result = await call(api.GET('/api/settings'));
		if (result.ok) schedules = result.data.schedules;
	}

	function save() {
		if (!stored) return;
		if (needsAllConfirm(stored, update)) confirmAll = true;
		else void send();
	}

	async function send() {
		confirmAll = false;
		saving = true;
		const result = await call(api.PUT('/api/settings', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		apply(result.data);
		toast('Saved', 'good');
	}

	function revert() {
		if (stored) form = { ...stored };
	}

	function runNow(name: ScheduleName) {
		if (name === 'retention') confirmRetention = true;
		else void actions[name].start();
	}

	onMount(() => {
		void load();
	});
	onDestroy(() => {
		for (const action of Object.values(actions)) action.stop();
	});

	function intervalKey(name: ScheduleName) {
		return name === 'library_sync'
			? 'sync_interval_minutes'
			: name === 'db_backup'
				? 'db_backup_interval_hours'
				: 'retention_interval_hours';
	}
</script>

{#if error}
	<Notice tone="bad" message="The settings could not be loaded. {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !form || !stored}
	<Notice tone="loading" message="Loading the settings…" />
{:else}
	<div class="st-cards">
		<section class="st-card" aria-labelledby="after-run">
			<div class="st-head"><h3 id="after-run">After a run</h3></div>
			<div class="st-row">
				<span class="st-label" id="policy-label">Deploy policy</span>
				<div class="st-value">
					<div class="seg" role="radiogroup" aria-labelledby="policy-label">
						{#each POLICIES as policy (policy)}
							<label class:on={form.deploy_policy === policy}>
								<input
									type="radio"
									name="deploy-policy"
									value={policy}
									bind:group={form.deploy_policy}
									data-testid="policy-{policy}"
								/>
								{POLICY_LABELS[policy]}
							</label>
						{/each}
					</div>
					<p
						class="st-note policy-line"
						class:bad={form.deploy_policy === 'all'}
						data-testid="policy-line"
					>
						{POLICY_LINES[form.deploy_policy]}
					</p>
				</div>
				<span></span>
			</div>
			<div class="st-row">
				<span class="st-label">Run new movies</span>
				<span class="st-note">Queues a run for each movie a sync adds.</span>
				<span class="st-end">
					<Switch
						bind:checked={form.run_new_movies}
						label={form.run_new_movies ? 'On' : 'Off'}
						testid="run-new-movies"
					/>
				</span>
			</div>
		</section>

		<section class="st-card" aria-labelledby="schedules">
			<div class="st-head"><h3 id="schedules">Schedules</h3></div>
			{#each schedules as schedule (schedule.name)}
				{@const key = intervalKey(schedule.name)}
				{@const action = actions[schedule.name]}
				<div class="st-row" data-testid="schedule-{schedule.name}">
					<span class="st-label" id="schedule-{schedule.name}-label"
						>{SCHEDULE_LABELS[schedule.name]}</span
					>
					<span class="st-value lines">
						<span data-testid="schedule-{schedule.name}-next">
							Next: {schedule.interval > 0
								? schedule.next_due_at
									? formatWhen(schedule.next_due_at)
									: 'Not yet set'
								: 'Off'}
						</span>
						<span class="st-note last" data-testid="schedule-{schedule.name}-last">
							{#if action.job && !['succeeded', 'failed', 'cancelled'].includes(action.job.state)}
								Last: <StateBadge state={action.job.state} />
							{:else if schedule.last_job}
								Last: <StateBadge state={schedule.last_job.state} />
								{formatWhen(schedule.last_job.finished_at ?? schedule.last_job.created_at)}
							{:else}
								Last: None
							{/if}
						</span>
					</span>
					<span class="st-end">
						<select
							class="control"
							aria-labelledby="schedule-{schedule.name}-label"
							bind:value={form[key]}
							data-testid="schedule-{schedule.name}-interval"
						>
							{#each intervalOptions(schedule.name, stored[key]) as option (option.value)}
								<option value={option.value}>{option.label}</option>
							{/each}
						</select>
						<Button
							busy={action.active}
							onclick={() => runNow(schedule.name)}
							data-testid="schedule-{schedule.name}-run">Run now</Button
						>
					</span>
				</div>
			{/each}
		</section>
	</div>
	<SaveFooter {dirty} {saving} onSave={save} onRevert={revert} />
{/if}

<ConfirmDialog
	open={confirmAll}
	title="Deploy policy: All?"
	message="Every later run writes its top pick into the movie's folder, replacing posters chosen by the owner."
	confirmLabel="Save"
	tone="bad"
	onConfirm={send}
	onCancel={() => (confirmAll = false)}
/>

<ConfirmDialog
	open={confirmRetention}
	title="Run retention now?"
	message="Retention deletes what its rules name now: old jobs, runs, copies, and cache files."
	confirmLabel="Run now"
	tone="bad"
	onConfirm={() => {
		confirmRetention = false;
		void actions.retention.start();
	}}
	onCancel={() => (confirmRetention = false)}
/>

<style>
	.seg {
		display: inline-flex;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		overflow: hidden;
	}
	.seg label {
		position: relative;
		display: inline-flex;
		align-items: center;
		min-height: 32px;
		padding: 0 16px;
		color: var(--muted);
		font-size: 13px;
		cursor: pointer;
	}
	.seg label + label {
		border-left: 1px solid var(--line2);
	}
	.seg label:hover {
		color: var(--text);
	}
	.seg label.on {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.seg input {
		position: absolute;
		opacity: 0;
		inset: 0;
		margin: 0;
		cursor: pointer;
	}
	.seg label:has(input:focus-visible) {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
	.policy-line {
		margin: 8px 0 0;
	}
	.lines {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.last {
		display: inline-flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 6px;
	}
</style>
