<script lang="ts">
	/** The Settings page's Automation tab: what happens after a run, the poster's file name,
	 *  and the three schedules. Edits wait for Save (one request with what changed); "Run now"
	 *  acts at once. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type {
		AppSettings,
		AppSettingsInfo,
		PosterNameInfo,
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
	import DeployPolicyField from './DeployPolicyField.svelte';
	import PosterNameField from './PosterNameField.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		AUTOMATION_KEYS,
		changes,
		intervalOptions,
		nameChangeMessage,
		needsAllConfirm,
		needsNameConfirm,
		posterExample,
		posterPatternProblem,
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
	let confirmName = $state(false);
	let confirmRetention = $state(false);
	// A Save may ask twice (the policy "All", then a changed poster name); each answer once.
	let allConfirmed = false;
	let nameConfirmed = false;

	let nameInfo = $state<PosterNameInfo | null>(null);
	let nameField = $state<ReturnType<typeof PosterNameField> | null>(null);
	// An API older than the setting sends no name; the row then stays hidden.
	const hasName = $derived(typeof stored?.poster_file_name === 'string');
	const nameProblem = $derived(
		form && hasName ? posterPatternProblem(form.poster_file_name) : null
	);
	const example = $derived(
		form && hasName
			? posterExample(form.poster_file_name, nameInfo?.example_movie_file ?? null)
			: null
	);

	const update = $derived(stored && form ? changes(stored, form, AUTOMATION_KEYS) : {});
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});

	const retention = new JobAction(
		() => call(api.POST('/api/schedules/{name}/run', { params: { path: { name: 'retention' } } })),
		SCHEDULE_LABELS.retention,
		() => void refreshSchedules()
	);
	const posterRecovery = new JobAction(
		() =>
			call(
				api.POST('/api/schedules/{name}/run', { params: { path: { name: 'poster_recovery' } } })
			),
		SCHEDULE_LABELS.poster_recovery,
		() => void refreshSchedules()
	);

	function apply(info: AppSettingsInfo) {
		stored = info.values;
		form = { ...info.values };
		schedules = info.schedules;
		nameField?.reset(info.values.poster_file_name);
	}

	async function load() {
		error = null;
		const [result, names] = await Promise.all([
			call(api.GET('/api/settings')),
			call(api.GET('/api/settings/poster-name'))
		]);
		nameInfo = names.ok ? names.data : null;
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
		if (!allConfirmed && needsAllConfirm(stored, update)) {
			confirmAll = true;
			return;
		}
		const recorded = nameInfo ? nameInfo.posters_recorded : null;
		if (!nameConfirmed && needsNameConfirm(stored, update, recorded)) {
			confirmName = true;
			return;
		}
		void send();
	}

	function cancelSave() {
		confirmAll = confirmName = false;
		allConfirmed = nameConfirmed = false;
	}

	async function send() {
		confirmAll = confirmName = false;
		allConfirmed = nameConfirmed = false;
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
		if (!stored) return;
		form = { ...stored };
		nameField?.reset(stored.poster_file_name);
	}

	onMount(() => {
		void load();
	});
	onDestroy(() => {
		retention.stop();
		posterRecovery.stop();
	});

	function intervalKey(name: ScheduleName) {
		return name === 'library_sync'
			? 'sync_interval_minutes'
			: name === 'poster_recovery'
				? 'poster_recovery_interval_hours'
				: name === 'db_backup'
					? 'db_backup_interval_hours'
					: 'retention_interval_hours';
	}
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="st-cards">
		<section class="st-card" aria-labelledby="after-run">
			<div class="st-head"><h2 id="after-run">After a run</h2></div>
			<DeployPolicyField bind:value={form.deploy_policy} />
			{#if hasName}
				<PosterNameField
					bind:this={nameField}
					bind:pattern={form.poster_file_name}
					exampleMovieFile={nameInfo?.example_movie_file ?? null}
				/>
			{/if}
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
			<div class="st-head"><h2 id="schedules">Schedules</h2></div>
			{#each schedules as schedule (schedule.name)}
				{@const key = intervalKey(schedule.name)}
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
							{#if schedule.name === 'retention' && retention.job && !['succeeded', 'failed', 'cancelled'].includes(retention.job.state)}
								Last: <StateBadge state={retention.job.state} />
							{:else if schedule.name === 'poster_recovery' && posterRecovery.job && !['succeeded', 'failed', 'cancelled'].includes(posterRecovery.job.state)}
								Last: <StateBadge state={posterRecovery.job.state} />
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
						{#if schedule.name === 'poster_recovery'}
							<Button
								busy={posterRecovery.active}
								onclick={() => void posterRecovery.start()}
								data-testid="schedule-{schedule.name}-run">Run now</Button
							>
						{:else if schedule.name === 'retention'}
							<Button
								busy={retention.active}
								onclick={() => (confirmRetention = true)}
								data-testid="schedule-{schedule.name}-run">Run now</Button
							>
						{/if}
					</span>
				</div>
			{/each}
		</section>
	</div>
	<SaveFooter {dirty} valid={nameProblem === null} {saving} onSave={save} onRevert={revert} />
{/if}

<ConfirmDialog
	open={confirmAll}
	title="Deploy policy: All?"
	message="Future runs write the top pick to each movie folder, replacing your posters."
	confirmLabel="Save"
	tone="bad"
	onConfirm={() => {
		confirmAll = false;
		allConfirmed = true;
		save();
	}}
	onCancel={cancelSave}
/>

<ConfirmDialog
	open={confirmName}
	title="Change the poster file name?"
	message={nameChangeMessage(nameInfo ? nameInfo.posters_recorded : null, example)}
	confirmLabel="Save"
	onConfirm={() => {
		confirmName = false;
		nameConfirmed = true;
		save();
	}}
	onCancel={cancelSave}
/>

<ConfirmDialog
	open={confirmRetention}
	title="Run retention now?"
	message="Deletes old jobs, runs, copies, and cache files now."
	confirmLabel="Run now"
	tone="bad"
	onConfirm={() => {
		confirmRetention = false;
		void retention.start();
	}}
	onCancel={() => (confirmRetention = false)}
/>

<style>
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
