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
	import { duration } from '#lib/features/taste/evaluation.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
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
		type FilterKey
	} from './engine.ts';
	import './settings-rows.css';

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
			estimateError = 'No blind evaluation has finished yet.';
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
		{ key: 'min_aesthetic_rescued', label: 'Minimum with a strong taste match' },
		{
			key: 'group_similarity',
			label: 'Design grouping',
			note: 'Similarity needed to share a design'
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
			note: 'Reads a reduced copy when no title is found.'
		},
		{
			key: 'second_read_rule',
			label: 'Second-read rule',
			note: 'Ignores a repeated reading of the title.'
		},
		{
			key: 'title_piece_rule',
			label: 'Title-piece rule',
			note: 'Counts partial matches as the title.'
		}
	];

	const correctionNote = $derived(
		info
			? info.learned_correction.in_use
				? 'In use'
				: `Movies answered: ${info.learned_correction.answered} of ${info.learned_correction.needed} needed`
			: ''
	);
	const evaluationMovies = $derived(positiveExemplars || (info?.evaluation?.figures.total ?? 0));
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !form || !info || !stored || !defaults}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="st-cards">
		<ProcessorCard />
		<section class="st-card" aria-labelledby="posters">
			<div class="st-head"><h2 id="posters">Posters</h2></div>
			<div class="st-row" data-testid="text-profile-row">
				<span class="st-label">Text profile</span>
				<span class="st-value"><TextProfileButton /></span>
				<span></span>
			</div>
			<div class="st-row">
				<span class="st-label" id="correction-label">Learned correction</span>
				<span class="st-note" data-testid="correction-progress">{correctionNote}</span>
				<span class="st-end">
					<Segmented
						name="learned-correction"
						labelledby="correction-label"
						options={CORRECTION_OPTIONS}
						bind:value={form.learned_correction}
						testid="correction"
					/>
				</span>
			</div>
		</section>

		<div class="advanced-head">
			<Switch bind:checked={advanced} label="Advanced" testid="advanced" />
		</div>

		{#if advanced}
			<div id="engine-advanced" class="st-cards">
				<section class="st-card" aria-labelledby="weights">
					<div class="st-head weights-head">
						<h2 id="weights">Ranking weights</h2>
						<Button disabled={atDefaults} onclick={resetWeights} data-testid="reset-weights"
							>Reset to defaults</Button
						>
					</div>
					{#if estimateError}
						<p class="st-note estimate-off" data-testid="estimate-error">
							Estimate: unavailable. {estimateError}
						</p>
					{:else}
						<div class="figures" aria-live="polite" data-testid="estimate">
							{#each [{ key: 'top_pick', label: 'Top pick' }, { key: 'first_three', label: 'First 3 designs' }, { key: 'first_five', label: 'First 5 designs' }] as const as figure (figure.key)}
								<div class="figure">
									<span class="st-note">{figure.label}</span>
									<b data-testid="figure-{figure.key}">{shown ? shown[figure.key] : '–'}</b>
									<span class="st-note">
										{#if estimate && !atDefaults}
											Default: {estimate.defaults[figure.key]} of {estimate.defaults.total}
										{:else if estimate}
											of {shown?.total ?? estimate.weights.total}
										{:else}
											&nbsp;
										{/if}
									</span>
								</div>
							{/each}
						</div>
						{#if said}
							<p class="st-note verdict {said.tone}" data-testid="verdict">{said.text}</p>
						{/if}
					{/if}
					{#each groups as group (group.family)}
						<div class="family" role="group" aria-label={group.family}>
							<span class="st-note family-name">{group.family}</span>
							{#each group.rows as row (row.key)}
								{@const changed = !sameWeight(form.weights[row.key], defaults.weights[row.key])}
								<div class="weight">
									<label for="weight-{row.key}">{row.label}</label>
									<span class="track">
										<span
											class="tick"
											style:left="calc(8px + (100% - 16px) * {defaults.weights[row.key] /
												WEIGHT_MAX})"
											aria-hidden="true"
										></span>
										<input
											id="weight-{row.key}"
											type="range"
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
						<p class="st-note taste-line" data-testid="taste-line">
							Estimate undervalues Taste match because blind runs exclude each movie's own poster.
						</p>
					{/if}
				</section>

				<section class="st-card" aria-labelledby="filters">
					<div class="st-head"><h2 id="filters">Filters</h2></div>
					{#each FILTERS as filter (filter.key)}
						<div class="st-row">
							<span class="st-label" id="filter-{filter.key}-label">{filter.label}</span>
							<span class="st-note">{filter.note ?? ''}</span>
							<span class="st-end">
								<select
									class="control"
									aria-labelledby="filter-{filter.key}-label"
									bind:value={form[filter.key]}
									data-testid="filter-{filter.key}"
								>
									{#each filterOptions(filter.key, stored[filter.key], defaults[filter.key]) as option (option.value)}
										<option value={option.value}>{option.label}</option>
									{/each}
								</select>
							</span>
						</div>
					{/each}
					{#if form.min_aesthetic_rescued > form.min_aesthetic}
						<p class="st-note bad" data-testid="filter-error">
							Strong-match minimum cannot exceed minimum aesthetic score.
						</p>
					{/if}
				</section>

				<section class="st-card" aria-labelledby="reader">
					<div class="st-head"><h2 id="reader">Text reader</h2></div>
					{#each RULES as rule (rule.key)}
						<div class="st-row">
							<span class="st-label">{rule.label}</span>
							<span class="st-note">{rule.note}</span>
							<span class="st-end">
								<Switch
									bind:checked={form[rule.key]}
									label={form[rule.key] ? 'On' : 'Off'}
									testid="rule-{rule.key}"
								/>
							</span>
						</div>
					{/each}
				</section>
			</div>
		{/if}

		{#if !dirty && !info.measured}
			<section class="st-card measure" data-testid="not-measured">
				<div class="st-row">
					<span class="st-label">Not measured since last change</span>
					<span class="st-note">
						{#if run.current}
							Blind evaluation {run.current.id}: running
						{:else if run.note}
							{run.note}
						{:else if evaluationMovies > 0}
							Estimated time: {duration(evaluationMovies)}
						{/if}
					</span>
					<span class="st-end">
						<Button
							busy={run.busy || run.current !== null}
							disabled={run.current !== null}
							onclick={() => (run.confirming = true)}
							data-testid="run-evaluation">Run blind evaluation</Button
						>
					</span>
				</div>
			</section>
		{/if}
	</div>
	<SaveFooter
		{dirty}
		{valid}
		{saving}
		onSave={save}
		onRevert={revert}
		note="Applies to: New runs after saving"
	/>
{/if}

<ConfirmDialog
	open={run.confirming}
	title="Run blind evaluation?"
	message={evaluationMovies > 0
		? `Movies: ${evaluationMovies} · Estimated time: ${duration(evaluationMovies)} · Re-downloads candidates from TMDB. Posters, answers, and profile are unchanged.`
		: 'Re-downloads candidates from TMDB. Posters, answers, and profile are unchanged.'}
	confirmLabel="Run evaluation"
	busy={run.busy}
	onConfirm={() => run.start()}
	onCancel={() => (run.confirming = false)}
/>

<style>
	.advanced-head {
		margin: 6px 2px 0;
		font-weight: 600;
	}
	.weights-head :global(button) {
		margin-left: auto;
	}
	.measure .st-row {
		border-top: 0;
		padding-top: 0;
		padding-bottom: 0;
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 12px;
		padding: 12px 0 6px;
		border-top: 1px solid var(--line);
	}
	.figure {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.figure b {
		font-size: 26px;
		font-weight: 600;
		line-height: 1.25;
		font-variant-numeric: tabular-nums;
	}
	.verdict {
		margin: 0 0 6px;
	}
	.verdict.good {
		color: var(--good);
	}
	.verdict.bad,
	.bad {
		color: var(--bad);
	}
	.estimate-off {
		padding: 12px 0;
		margin: 0;
		border-top: 1px solid var(--line);
	}

	.family {
		padding: 8px 0 2px;
		border-top: 1px solid var(--line);
	}
	.family-name {
		display: block;
		margin-bottom: 2px;
	}
	.weight {
		display: grid;
		grid-template-columns: 150px minmax(0, 1fr) 44px;
		align-items: center;
		gap: 12px;
		min-height: 34px;
		font-size: 13px;
	}
	.weight .track {
		position: relative;
	}
	.weight input {
		display: block;
		width: 100%;
		margin: 0;
		accent-color: var(--gold);
	}
	.weight input:focus-visible {
		outline: 2px solid var(--gold);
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
	.number {
		text-align: right;
		font-variant-numeric: tabular-nums;
		color: var(--muted);
	}
	.number.changed {
		color: var(--gold-copy);
		font-weight: 600;
	}
	.taste-line {
		margin: 8px 0 0;
	}
	@media (max-width: 640px) {
		.weight {
			grid-template-columns: 110px minmax(0, 1fr) 40px;
			gap: 8px;
		}
		.figure b {
			font-size: 22px;
		}
	}
</style>
