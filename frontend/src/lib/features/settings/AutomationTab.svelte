<script lang="ts">
	/** The Settings page's Automation tab: what a run does and what happens after it, the poster's file name,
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
	import { JUMP_START_ACTIVE, JUMP_TEXT } from '#lib/features/jump-start/jumpStart.ts';
	import { isFinal } from '#lib/features/jobs/jobs.ts';
	import StateBadge from '#lib/features/jobs/StateBadge.svelte';
	import { formatWhen } from '#lib/format.ts';
	import { jumpStart, refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Select from '#lib/ui/Select.svelte';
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
		RUN_TYPE_TIP,
		RUN_TYPES,
		SCHEDULE_LABELS
	} from './settings.ts';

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

	/** Jump start holds the run type until the profile is built, and queues every run itself. */
	const locked = $derived($jumpStart?.locked ?? false);
	const paused = $derived($jumpStart?.state === 'active');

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

	/** The schedules with a "Run now" of their own. */
	const actions: Partial<Record<string, JobAction>> = {
		retention,
		poster_recovery: posterRecovery
	};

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
			if (result.code === JUMP_START_ACTIVE) {
				void refreshJumpStart();
				void readRunType();
			}
			return;
		}
		apply(result.data);
		toast('Saved', 'good');
		// With the profile built, saving a run type ends jump start.
		if (paused) void refreshJumpStart();
	}

	/** Jump start was started after this tab was opened: its row shows the run type that was set
	 *  with it. The other edits stay. */
	async function readRunType() {
		const info = await call(api.GET('/api/settings'));
		if (!info.ok || !stored || !form) return;
		stored.run_type = form.run_type = info.data.values.run_type;
	}

	const outdated = $derived(
		locked && (stored?.run_type === 'ranked' || form?.run_type === 'ranked')
	);
	$effect(() => {
		if (outdated) void readRunType();
	});

	function revert() {
		if (!stored) return;
		form = { ...stored };
		nameField?.reset(stored.poster_file_name);
	}

	onMount(() => {
		void load();
		void refreshJumpStart();
	});
	onDestroy(() => {
		retention.stop();
		posterRecovery.stop();
	});

	const INTERVAL_KEYS = {
		library_sync: 'sync_interval_minutes',
		poster_recovery: 'poster_recovery_interval_hours',
		db_backup: 'db_backup_interval_hours',
		retention: 'retention_interval_hours'
	} as const satisfies Record<ScheduleName, keyof AppSettings>;

	/** The job a schedule's own "Run now" follows, while it is under way. */
	function underWay(name: ScheduleName) {
		const job =
			name === 'retention' ? retention.job : name === 'poster_recovery' ? posterRecovery.job : null;
		return job && !isFinal(job.state) ? job : null;
	}

	function nextLine(schedule: ScheduleState): string {
		if (schedule.interval <= 0) return 'Next: None';
		return `Next: ${schedule.next_due_at ? formatWhen(schedule.next_due_at) : 'Not scheduled'}`;
	}
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<Card labelledby="after-run">
		<CardHead title="Runs and posters" id="after-run" />
		<Row
			label="Run type"
			labelId="run-type-label"
			note={locked ? JUMP_TEXT.runTypeLocked : 'Applies to: New runs'}
			noteTestid="run-type-note"
		>
			<div class="choice">
				<Segmented
					name="run-type"
					options={RUN_TYPES}
					bind:value={form.run_type}
					labelledby="run-type-label"
					disabled={locked}
					testid="run-type"
				/>
				<InfoTip label="About run types" text={RUN_TYPE_TIP} span />
			</div>
		</Row>
		<DeployPolicyField bind:value={form.deploy_policy} unranked={form.run_type === 'unranked'} />
		{#if hasName}
			<PosterNameField
				bind:this={nameField}
				bind:pattern={form.poster_file_name}
				exampleMovieFile={nameInfo?.example_movie_file ?? null}
			/>
		{/if}
		<Row
			label="Run new movies"
			note={paused ? JUMP_TEXT.newMoviesPaused : 'Applies to: Movies added by a sync'}
			noteTestid="run-new-movies-note"
		>
			{#snippet end()}
				<Switch
					bind:checked={form!.run_new_movies}
					label={form!.run_new_movies ? 'On' : 'Off'}
					disabled={paused}
					testid="run-new-movies"
				/>
			{/snippet}
		</Row>
	</Card>

	<Card labelledby="schedules">
		<CardHead title="Schedules" id="schedules" />
		{#each schedules as schedule (schedule.name)}
			{@const key = INTERVAL_KEYS[schedule.name]}
			{@const active = underWay(schedule.name)}
			{@const action = actions[schedule.name]}
			{#snippet times()}
				<span class="times">
					<span data-testid="schedule-{schedule.name}-next">{nextLine(schedule)}</span>
					<span class="last" data-testid="schedule-{schedule.name}-last">
						{#if active}
							Last: <StateBadge state={active.state} />
						{:else if schedule.last_job}
							Last: <StateBadge state={schedule.last_job.state} />
							{formatWhen(schedule.last_job.finished_at ?? schedule.last_job.created_at)}
						{:else}
							Last: None
						{/if}
					</span>
				</span>
			{/snippet}
			{#snippet runNow()}
				<Button
					busy={action?.active}
					onclick={() => {
						if (schedule.name === 'retention') confirmRetention = true;
						else void posterRecovery.start();
					}}
					data-testid="schedule-{schedule.name}-run">Run now</Button
				>
			{/snippet}
			<Row
				label={SCHEDULE_LABELS[schedule.name]}
				for="schedule-{schedule.name}"
				note={times}
				end={action ? runNow : undefined}
				testid="schedule-{schedule.name}"
			>
				<Select
					options={intervalOptions(schedule.name, stored[key])}
					bind:value={form[key]}
					width="160px"
					data-testid="schedule-{schedule.name}-interval"
				/>
			</Row>
			{#if action?.note}
				<Notice plain tone="bad" message={action.note} testid="schedule-{schedule.name}-note" />
			{/if}
		{/each}
	</Card>
	<SaveFooter {dirty} valid={nameProblem === null} {saving} onSave={save} onRevert={revert} />
{/if}

<ConfirmDialog
	open={confirmAll}
	title="Set deploy policy to All?"
	message="Every run writes its top pick to the movie folder, replacing your posters."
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
	message="Permanently deletes old jobs, runs, copies, and cache files."
	confirmLabel="Run now"
	tone="bad"
	onConfirm={() => {
		confirmRetention = false;
		void retention.start();
	}}
	onCancel={() => (confirmRetention = false)}
/>

<style>
	/* The options and what they mean: the explanation opens under both, as wide as they may be. */
	.choice {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-8);
		max-width: 420px;
	}
	.times {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-4) var(--space-16);
	}
	.last {
		display: inline-flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-6);
	}
</style>
