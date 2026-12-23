<script lang="ts">
	/** The Settings page's Engine tab: the processor, the text profile, the learned correction, and (behind
	 *  Advanced) the ranking weights with an estimate from the newest blind evaluation, the
	 *  filters, and the text reader's rules. Edits wait for Save; a save applies to runs
	 *  started after it and starts nothing. The processor and the text profile are not part of
	 *  Save or Reset: a change to either applies at once. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { EngineEstimate, EngineSettingsInfo, EngineValues } from '#lib/api/types.ts';
	import { EvaluationRun } from '#lib/features/taste/evaluationRun.svelte.ts';
	import { duration, evaluationConfirmation } from '#lib/features/taste/evaluation.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Select from '#lib/ui/Select.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import TextProfileButton from '#lib/features/text-profiles/TextProfileButton.svelte';
	import ProcessorCard from './ProcessorCard.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		engineChanges,
		engineValid,
		filterOptions,
		sameWeight,
		sameWeights,
		tasteBelowDefault,
		verdict,
		WEIGHT_MAX,
		WEIGHT_STEP,
		weightGroups,
		weightsProblem,
		type FilterKey
	} from './engine.ts';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	const ADVANCED_KEY = 'marquee:settings-engine-advanced';
	const groups = weightGroups();

	let info = $state<EngineSettingsInfo | null>(null);
	let form = $state<EngineValues | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let advanced = $state(false);
	let estimate = $state<EngineEstimate | null>(null);
	let estimateError = $state<string | null>(null);
	let positiveExemplars = $state<number>(0);

	const stored = $derived(info?.values ?? null);
	const defaults = $derived(info?.defaults ?? null);
	const update = $derived(stored && form ? engineChanges(stored, form) : {});
	const valid = $derived(form ? engineValid(form) : false);
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});

	const run = new EvaluationRun(() => void reload());

	function apply(next: EngineSettingsInfo) {
		info = next;
		form = structuredClone($state.snapshot(next.values)) as EngineValues;
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/settings/engine'));
		if (result.ok) apply(result.data);
		else error = result.message;
		await followRunning();
	}

	/** An evaluation already running (started here or on the Taste page): follow it, as the
	 *  Taste page does, so the tab says so and offers no second one. */
	async function followRunning() {
		const status = await call(api.GET('/api/taste'));
		if (status.ok) {
			run.sync(status.data.evaluation.running);
			positiveExemplars = status.data.exemplars['active']?.['positive'] ?? 0;
		}
	}

	/** After an evaluation ends: whether the values are measured now, edits kept. */
	async function reload() {
		const result = await call(api.GET('/api/settings/engine'));
		if (result.ok && info) info = { ...result.data, values: info.values };
	}

	// The estimate follows the sliders: a short wait after the last move, and an answer that
	// arrives after a newer question is dropped.
	let asked = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		if (!form || !advanced || !info) return;
		// Nothing to estimate from: said here, not asked for only to be refused.
		if (!info.evaluation) {
			estimate = null;
			estimateError = 'Completed blind evaluations: None';
			return;
		}
		const weights = { ...form.weights };
		clearTimeout(timer);
		timer = setTimeout(() => void ask(weights), 250);
	});

	async function ask(weights: EngineValues['weights']) {
		const id = ++asked;
		const result = await call(api.POST('/api/settings/engine/estimate', { body: { weights } }));
		if (id !== asked) return;
		if (result.ok) {
			estimate = result.data;
			estimateError = null;
		} else {
			estimate = null;
			estimateError = result.message;
		}
	}

	const atDefaults = $derived(
		form && defaults ? sameWeights(form.weights, defaults.weights) : true
	);
	// The form's weights are the saved ones, and the newest evaluation measured the saved
	// values: the figures are that evaluation's own.
	const savedMeasured = $derived(
		!!form && !!stored && !!info?.measured && sameWeights(form.weights, stored.weights)
	);
	const shown = $derived(
		savedMeasured && info?.evaluation ? info.evaluation.figures : (estimate?.weights ?? null)
	);
	const said = $derived(
		estimate && info
			? verdict(
					estimate.weights,
					estimate.defaults,
					atDefaults,
					info.evaluation ?? null,
					savedMeasured
				)
			: null
	);

	function resetWeights() {
		if (form && defaults) form.weights = { ...defaults.weights };
	}

	// Advanced stays as it was left, in this browser.
	let advancedRead = false;
	$effect(() => {
		const open = advanced;
		if (!advancedRead) return;
		try {
			localStorage.setItem(ADVANCED_KEY, open ? 'open' : 'closed');
		} catch {
			// Kept for this visit only.
		}
	});

	async function save() {
		saving = true;
		const result = await call(api.PUT('/api/settings/engine', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		apply(result.data);
		toast('Saved', 'good');
	}

	function revert() {
		if (info) form = structuredClone($state.snapshot(info.values)) as EngineValues;
	}

	onMount(() => {
		try {
			advanced = localStorage.getItem(ADVANCED_KEY) === 'open';
		} catch {
			advanced = false;
		}
		advancedRead = true;
		void load();
	});
	onDestroy(() => {
		clearTimeout(timer);
		run.stop();
	});

	const CORRECTION_OPTIONS = [
		{ value: 'auto', label: 'Auto' },
		{ value: 'off', label: 'Off' }
	] as const;

	const FILTERS: { key: FilterKey; label: string; note?: string }[] = [
		{ key: 'min_width', label: 'Minimum width' },
		{ key: 'min_aesthetic', label: 'Minimum aesthetic score' },
		{ key: 'min_aesthetic_rescued', label: 'Minimum aesthetic score, strong taste match' },
		{
			key: 'group_similarity',
			label: 'Design grouping',
			note: 'Minimum similarity within one design'
		}
	];

	const RULES: {
		key: 'small_copy_retry' | 'second_read_rule' | 'title_piece_rule';
		label: string;
		note: string;
	}[] = [
		{
			key: 'small_copy_retry',
			label: 'Smaller-copy retry',
			note: 'When no title is found: Reads a reduced copy'
		},
		{
			key: 'second_read_rule',
			label: 'Second-read rule',
			note: 'Repeated title readings: Ignored'
		},
		{
			key: 'title_piece_rule',
			label: 'Title-piece rule',
			note: 'Partial title matches: Counted as the title'
		}
	];

	const correctionNote = $derived(
		info
			? info.learned_correction.in_use
				? 'In use'
				: `Movies answered: ${info.learned_correction.answered} of ${info.learned_correction.needed}`
			: ''
	);
	const evaluationMovies = $derived(positiveExemplars || (info?.evaluation?.figures.total ?? 0));
	const weightsError = $derived(form ? weightsProblem(form.weights) : null);
	const measureLine = $derived(
		[
			'Last change: Not measured',
			run.current
				? `Blind evaluation ${run.current.id}: Running`
				: (run.note ??
					(evaluationMovies > 0 ? `Estimated time: ${duration(evaluationMovies)}` : null))
		]
			.filter(Boolean)
			.join(' · ')
	);

	const FIGURES = [
		{ key: 'top_pick', label: 'Top pick' },
		{ key: 'first_three', label: 'First 3 designs' },
		{ key: 'first_five', label: 'First 5 designs' }
	] as const;
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !form || !info || !stored || !defaults}
	<Notice tone="loading" message="Loading…" />
{:else}
	<ProcessorCard />
	<Card labelledby="posters">
		<CardHead title="Posters" id="posters" />
		<Row label="Text profile" testid="text-profile-row"><TextProfileButton /></Row>
		<Row
			label="Learned correction"
			labelId="correction-label"
			note={correctionNote}
			noteTestid="correction-progress"
		>
			<Segmented
				name="learned-correction"
				labelledby="correction-label"
				options={CORRECTION_OPTIONS}
				bind:value={form.learned_correction}
				testid="correction"
			/>
		</Row>
	</Card>

	<div class="advanced">
		<Switch bind:checked={advanced} label="Advanced" testid="advanced" />
	</div>

	{#if advanced}
		<Card labelledby="weights">
			<CardHead title="Ranking weights" id="weights">
				{#snippet actions()}
					<Button disabled={atDefaults} onclick={resetWeights} data-testid="reset-weights"
						>Reset to defaults</Button
					>
				{/snippet}
			</CardHead>
			{#if estimateError}
				<div class="estimate-off">
					<Note testid="estimate-error">Estimate: Unavailable · {estimateError}</Note>
				</div>
			{:else}
				<div class="figures" aria-live="polite" data-testid="estimate">
					{#each FIGURES as figure (figure.key)}
						<div class="figure">
							<Note>{figure.label}</Note>
							<b data-testid="figure-{figure.key}">{shown ? shown[figure.key] : '–'}</b>
							<Note>
								{#if estimate && !atDefaults}
									Default: {estimate.defaults[figure.key]} of {estimate.defaults.total}
								{:else if estimate}
									of {shown?.total ?? estimate.weights.total}
								{:else}
									&nbsp;
								{/if}
							</Note>
						</div>
					{/each}
				</div>
				{#if said}
					<div class="verdict"><Note tone={said.tone} testid="verdict">{said.text}</Note></div>
				{/if}
			{/if}
			{#each groups as group (group.family)}
				<div class="family" role="group" aria-label={group.family}>
					<span class="family-name">{group.family}</span>
					{#each group.rows as row (row.key)}
						{@const changed = !sameWeight(form.weights[row.key], defaults.weights[row.key])}
						<div class="weight">
							<label for="weight-{row.key}">{row.label}</label>
							<span class="track">
								<span
									class="tick"
									style:left="calc(8px + (100% - 16px) * {defaults.weights[row.key] / WEIGHT_MAX})"
									aria-hidden="true"
								></span>
								<input
									id="weight-{row.key}"
									type="range"
									style:--at={form.weights[row.key] / WEIGHT_MAX}
									min="0"
									max={WEIGHT_MAX}
									step={WEIGHT_STEP}
									bind:value={form.weights[row.key]}
									aria-valuetext="{form.weights[row.key].toFixed(2)}, default {defaults.weights[
										row.key
									].toFixed(2)}"
									data-testid="weight-{row.key}"
								/>
							</span>
							<span class="number" class:changed data-testid="weight-{row.key}-value"
								>{form.weights[row.key].toFixed(2)}</span
							>
						</div>
					{/each}
				</div>
			{/each}
			{#if tasteBelowDefault(form.weights, defaults.weights)}
				<div class="under">
					<Note testid="taste-line"
						>Estimate for Taste match: Too low (blind runs exclude each movie's own poster)</Note
					>
				</div>
			{/if}
			{#if weightsError}
				<Notice plain tone="bad" message={weightsError} testid="weights-error" />
			{/if}
		</Card>

		<Card labelledby="filters">
			<CardHead title="Filters" id="filters" />
			{#each FILTERS as filter (filter.key)}
				{@const refused =
					filter.key === 'min_aesthetic_rescued' && form.min_aesthetic_rescued > form.min_aesthetic}
				<Row
					label={filter.label}
					for="filter-{filter.key}"
					note={filter.note}
					error={refused
						? 'The minimum for a strong taste match must not exceed the minimum aesthetic score.'
						: null}
					errorTestid="filter-error"
				>
					<Select
						options={filterOptions(filter.key, stored[filter.key], defaults[filter.key])}
						bind:value={form[filter.key]}
						width="160px"
						data-testid="filter-{filter.key}"
					/>
				</Row>
			{/each}
		</Card>

		<Card labelledby="reader">
			<CardHead title="Text reader" id="reader" />
			{#each RULES as rule (rule.key)}
				<Row label={rule.label} note={rule.note}>
					{#snippet end()}
						<Switch
							bind:checked={form![rule.key]}
							label={form![rule.key] ? 'On' : 'Off'}
							testid="rule-{rule.key}"
						/>
					{/snippet}
				</Row>
			{/each}
		</Card>
	{/if}

	{#if !dirty && !info.measured}
		<Notice message={measureLine} testid="not-measured">
			{#snippet action()}
				<Button
					size="sm"
					busy={run.busy || run.current !== null}
					disabled={run.current !== null}
					onclick={() => (run.confirming = true)}
					data-testid="run-evaluation">Run blind evaluation</Button
				>
			{/snippet}
		</Notice>
	{/if}
	<SaveFooter
		{dirty}
		{valid}
		{saving}
		onSave={save}
		onRevert={revert}
		note="Applies to: New runs"
	/>
{/if}

<ConfirmDialog
	open={run.confirming}
	title="Run blind evaluation?"
	message={evaluationConfirmation(evaluationMovies)}
	confirmLabel="Run blind evaluation"
	busy={run.busy}
	onConfirm={() => run.start()}
	onCancel={() => (run.confirming = false)}
/>

<style>
	/* What the switch opens: its own line between the cards, ruled to the right edge. */
	.advanced {
		display: flex;
		align-items: center;
		gap: var(--space-12);
		font-weight: 600;
	}
	.advanced::after {
		content: '';
		flex: 1;
		height: 1px;
		background: var(--line);
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: var(--space-12);
		padding: var(--space-12) 0 var(--space-6);
		border-top: 1px solid var(--line);
	}
	.figure b {
		font-size: var(--fs-figure);
		font-weight: 600;
		line-height: 1.25;
		font-variant-numeric: tabular-nums;
	}
	.verdict {
		margin-bottom: var(--space-6);
	}
	.estimate-off {
		padding: var(--space-12) 0;
		border-top: 1px solid var(--line);
	}
	.under {
		padding: var(--space-8) 0;
	}

	.family {
		padding: 8px 0 2px;
		border-top: 1px solid var(--line);
	}
	.family-name {
		display: block;
		margin-bottom: 2px;
		color: var(--faint);
		font-size: var(--fs-note);
	}
	.weight {
		display: grid;
		grid-template-columns: minmax(120px, 170px) minmax(0, 1fr) 44px;
		align-items: center;
		gap: 12px;
		min-height: var(--control-h);
		font-size: var(--fs-control);
	}
	.weight .track {
		position: relative;
	}
	.weight input {
		display: block;
		width: 100%;
		height: 16px;
		margin: 0;
		cursor: pointer;
	}
	/* Drawn here, because the browser's own slider has a near-black track in the light theme.
	   With forced colours that one stays, since a background drawn here would be lost.
	   The two engines need a rule each: a list with a part one of them does not know is
	   dropped whole. The gold ends under the middle of the handle. */
	@media (forced-colors: none) {
		.weight input {
			appearance: none;
			background: none;
		}
		.weight input::-webkit-slider-runnable-track {
			height: 4px;
			border-radius: var(--radius-pill);
			background: linear-gradient(
				to right,
				var(--gold) calc(8px + (100% - 16px) * var(--at)),
				var(--faint) 0
			);
		}
		.weight input::-moz-range-track {
			height: 4px;
			border-radius: var(--radius-pill);
			background: linear-gradient(
				to right,
				var(--gold) calc(8px + (100% - 16px) * var(--at)),
				var(--faint) 0
			);
		}
		.weight input::-webkit-slider-thumb {
			width: 16px;
			height: 16px;
			margin-top: -6px;
			appearance: none;
			border: 0;
			border-radius: var(--radius-pill);
			background: var(--gold);
		}
		.weight input::-moz-range-thumb {
			width: 16px;
			height: 16px;
			border: 0;
			border-radius: var(--radius-pill);
			background: var(--gold);
		}
	}
	.weight input:focus-visible {
		outline-offset: 3px;
	}
	.tick {
		position: absolute;
		top: -6px;
		width: 2px;
		height: 5px;
		background: var(--muted);
		transform: translateX(-1px);
	}
	@media (forced-colors: active) {
		.tick {
			background: CanvasText;
		}
	}
	.number {
		text-align: right;
		font-variant-numeric: tabular-nums;
		color: var(--muted);
	}
	.number.changed {
		color: var(--gold-copy);
		font-weight: 600;
	}
	@media (max-width: 720px) {
		.weight {
			grid-template-columns: 110px minmax(0, 1fr) 40px;
			gap: 8px;
		}
	}
</style>
