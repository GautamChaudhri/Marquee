<script lang="ts">
	/** Step 4: the poster's file name, and what happens after a run. The rows are the
	 *  Automation tab's own; Continue saves what changed through the same route and asks the
	 *  same questions first ("All", a new name once posters are recorded). */
	import { onMount, untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings, PosterNameInfo } from '#lib/api/types.ts';
	import DeployPolicyField from '#lib/features/settings/DeployPolicyField.svelte';
	import PosterNameField from '#lib/features/settings/PosterNameField.svelte';
	import {
		changes,
		nameChangeMessage,
		needsAllConfirm,
		needsNameConfirm,
		posterExample,
		posterPatternProblem
	} from '#lib/features/settings/settings.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import StepFooter from './StepFooter.svelte';

	const KEYS = ['deploy_policy', 'run_new_movies', 'poster_file_name'] as const;

	let {
		dirty = $bindable(false),
		onBack,
		onNext
	}: { dirty?: boolean; onBack: () => void; onNext: () => void } = $props();

	let stored = $state<AppSettings | null>(null);
	let form = $state<AppSettings | null>(null);
	let nameInfo = $state<PosterNameInfo | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let asking = $state<'all' | 'name' | null>(null);
	let allConfirmed = false;
	let nameConfirmed = false;

	const update = $derived(stored && form ? changes(stored, form, KEYS) : {});
	const problem = $derived(form ? posterPatternProblem(form.poster_file_name) : null);
	const example = $derived(
		form ? posterExample(form.poster_file_name, nameInfo?.example_movie_file ?? null) : null
	);

	$effect(() => {
		const changed = Object.keys(update).length > 0;
		untrack(() => (dirty = changed));
	});

	async function load() {
		error = null;
		const [result, names] = await Promise.all([
			call(api.GET('/api/settings')),
			call(api.GET('/api/settings/poster-name'))
		]);
		nameInfo = names.ok ? names.data : null;
		if (!result.ok) {
			error = result.message;
			return;
		}
		stored = result.data.values;
		form = { ...result.data.values };
	}

	/** Save what changed, asking first where the Automation tab asks, then move on. */
	async function next() {
		if (!stored || problem) return;
		if (Object.keys(update).length === 0) {
			onNext();
			return;
		}
		if (!allConfirmed && needsAllConfirm(stored, update)) {
			asking = 'all';
			return;
		}
		if (!nameConfirmed && needsNameConfirm(stored, update, nameInfo?.posters_recorded ?? null)) {
			asking = 'name';
			return;
		}
		allConfirmed = nameConfirmed = false;
		saving = true;
		const result = await call(api.PUT('/api/settings', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		stored = result.data.values;
		form = { ...result.data.values };
		dirty = false;
		toast('Saved', 'good');
		onNext();
	}

	function cancel() {
		asking = null;
		allConfirmed = nameConfirmed = false;
	}

	onMount(() => {
		void load();
	});
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !form}
	<Notice tone="loading" message="Loading…" />
{:else}
	<Card aria-label="Poster file name">
		<PosterNameField
			bind:pattern={form.poster_file_name}
			exampleMovieFile={nameInfo?.example_movie_file ?? null}
		/>
	</Card>
	<Card labelledby="after-run">
		<CardHead title="Runs" id="after-run" />
		<DeployPolicyField bind:value={form.deploy_policy} unranked={form.run_type === 'unranked'} />
		<Row label="Run new movies" note="Applies to: Movies added by a sync">
			{#snippet end()}
				<Switch
					bind:checked={form!.run_new_movies}
					label={form!.run_new_movies ? 'On' : 'Off'}
					testid="run-new-movies"
				/>
			{/snippet}
		</Row>
	</Card>
{/if}

<StepFooter
	label="Continue"
	{onBack}
	onNext={() => void next()}
	disabled={!form || problem !== null}
	busy={saving}
/>

<ConfirmDialog
	open={asking === 'all'}
	title="Set deploy policy to All?"
	message="Every run writes its top pick to the movie folder, replacing your posters."
	confirmLabel="Save"
	tone="bad"
	onConfirm={() => {
		asking = null;
		allConfirmed = true;
		void next();
	}}
	onCancel={cancel}
/>

<ConfirmDialog
	open={asking === 'name'}
	title="Change the poster file name?"
	message={nameChangeMessage(nameInfo ? nameInfo.posters_recorded : null, example)}
	confirmLabel="Save"
	onConfirm={() => {
		asking = null;
		nameConfirmed = true;
		void next();
	}}
	onCancel={cancel}
/>
