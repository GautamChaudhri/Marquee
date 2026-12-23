<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { FeedbackResult, Job, MapPoint, TasteMap } from '#lib/api/types.ts';
	import { followJob, isFinal, jobLine } from '#lib/features/jobs/jobs.ts';
	import {
		colourise,
		litIndices,
		SETTINGS,
		settingOf,
		toggleLit,
		unavailable,
		type Palette,
		type SettingKey
	} from '#lib/features/taste/map/colour.ts';
	import MapCanvas from '#lib/features/taste/map/MapCanvas.svelte';
	import MapDetail from '#lib/features/taste/map/MapDetail.svelte';
	import MapLegend from '#lib/features/taste/map/MapLegend.svelte';
	import { readPalette, type Ink } from '#lib/features/taste/map/palette.ts';
	import { loadStored, saveStored } from '#lib/features/taste/map/stored.ts';
	import { reasonText } from '#lib/features/taste/taste.ts';
	import { formatDay, formatWhen } from '#lib/format.ts';
	import { pressOnce } from '#lib/heldKey.ts';
	import { theme } from '#lib/stores/theme.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import FactList from '#lib/ui/FactList.svelte';
	import Field from '#lib/ui/Field.svelte';
	import ListButton from '#lib/ui/ListButton.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import SearchField from '#lib/ui/SearchField.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Select from '#lib/ui/Select.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	/** The taste map: the posters Marquee learns from, laid out by likeness in 2D or 3D,
	 *  coloured by one chosen fact with a legend that always matches. */
	let answer = $state<TasteMap | null>(null);
	let error = $state<string | null>(null);
	let job = $state<Job | null>(null);
	/** What failed: a build that was refused, or a job that could not be read. */
	let jobNote = $state<string | null>(null);
	let busy = $state(false);
	let details = $state(false);
	let confirming = $state(false);

	let view = $state<'2d' | '3d'>('2d');
	let setting = $state<SettingKey>('genre');
	let sway = $state(true);
	/** The system asks for less motion: the sway stays off, whatever is stored. */
	let lessMotion = $state(false);
	/** The lit classes by key (null: all lit); the canvas and the legend get indices. */
	let litKeys = $state<Set<string> | null>(null);
	let selected = $state<number | null>(null);
	let query = $state('');
	let findOpen = $state(false);
	let findField = $state<HTMLInputElement | null>();
	let restored = false;

	let palette = $state<Palette | null>(null);
	let ink = $state<Ink | null>(null);
	let canvas = $state<MapCanvas>();
	let stopFollow: () => void = () => {};

	const points = $derived(answer?.state === 'ready' ? answer.points : []);
	const groups = $derived(answer?.groups ?? []);
	const byId = $derived(new Map(points.map((p) => [p.exemplar_id, p])));
	const reasons = $derived(
		new Map(SETTINGS.map((s) => [s.key, unavailable(s, points, groups)] as const))
	);
	const colours = $derived(palette ? colourise(points, setting, palette, groups) : null);
	const lit = $derived(colours ? litIndices(colours.classes, litKeys) : null);
	const selectedPoint = $derived(selected !== null ? (byId.get(selected) ?? null) : null);
	const running = $derived(job !== null && !isFinal(job.state));
	/** Why the last build failed, once one has. */
	const failure = $derived(
		job?.state === 'failed' ? reasonText(job.error ?? 'Reason not recorded') : null
	);
	const asked = $derived(query.trim().length > 0);
	const matches = $derived(
		!asked
			? []
			: points.filter((p) => p.title.toLowerCase().includes(query.trim().toLowerCase())).slice(0, 8)
	);

	function readTheme() {
		const read = readPalette();
		palette = read.palette;
		ink = read.ink;
	}

	/** A poster was removed from the panel: its point stays until the map is rebuilt for the
	 *  new profile, and says it was removed. */
	function removed(result: FeedbackResult) {
		if (answer?.state !== 'ready') return;
		for (const ended of result.exemplars.ended) {
			const point = answer.points.find((p) => p.exemplar_id === ended.id);
			if (point) {
				point.state = ended.state;
				point.ended_by_event_id = ended.ended_by_event_id;
			}
		}
	}

	let reads = 0;
	let gone = false;

	async function load() {
		const mine = ++reads;
		error = null;
		const result = await call(api.GET('/api/taste/map'));
		// Another read has started since, or the page is gone: this answer is an old one.
		if (mine !== reads || gone) return;
		if (!result.ok) {
			error = result.message;
			return;
		}
		answer = result.data;
		if (selected !== null && !result.data.points.some((p) => p.exemplar_id === selected))
			selected = null;
		if (!restored && result.data.state === 'ready') {
			restored = true;
			const disabled = new Set(
				SETTINGS.filter((s) => unavailable(s, result.data.points, result.data.groups)).map(
					(s) => s.key
				)
			);
			const stored = loadStored(disabled);
			setting = stored.colour;
			sway = stored.sway;
			if (stored.view === '3d') {
				view = '3d';
				await tick();
				canvas?.startAt('3d');
			}
		}
		const found = result.data.job;
		if (found && !isFinal(found.state)) follow(found);
		else if (found?.state === 'failed') job = found;
		else if (!running) job = null;
	}

	function follow(start: Job) {
		job = start;
		stopFollow();
		stopFollow = followJob(
			start.id,
			(next) => {
				job = next;
				jobNote = null;
				if (isFinal(next.state)) void load();
			},
			(message) => (jobNote = `Failed to load: ${message}`)
		);
	}

	async function build(fresh: boolean) {
		if (busy || running) return;
		busy = true;
		jobNote = null;
		const result = await call(api.POST('/api/taste/map', { body: { fresh } }));
		if (gone) return;
		busy = false;
		confirming = false;
		if (!result.ok) {
			jobNote = `Not queued: ${result.message}`;
			return;
		}
		follow(result.data);
	}

	function choose(key: SettingKey) {
		setting = key;
		litKeys = null;
		saveStored({ view, colour: key, sway });
	}

	function setView(next: '2d' | '3d') {
		if (next === view) return;
		view = next;
		canvas?.setView(next);
		saveStored({ view: next, colour: setting, sway });
	}

	function toggleSway() {
		sway = !sway;
		saveStored({ view, colour: setting, sway });
	}

	/** Select a poster; one the legend hides brings every class back. */
	function select(id: number | null) {
		selected = id;
		if (id === null || lit === null || !colours) return;
		const index = points.findIndex((p) => p.exemplar_id === id);
		if (index >= 0 && !lit.has(colours.classOf[index])) litKeys = null;
	}

	function goTo(id: number) {
		select(id);
		canvas?.focus(id);
	}

	function find(point: MapPoint) {
		query = point.title;
		findOpen = false;
		goTo(point.exemplar_id);
		// The list is gone, and with it the row that was pressed.
		findField?.focus();
	}

	function onFindKey(e: KeyboardEvent) {
		if (e.key !== 'Escape' || !findOpen) return;
		findOpen = false;
		// A row that had the focus is gone with the list.
		findField?.focus();
	}

	function toggle(index: number, add: boolean) {
		if (!colours) return;
		litKeys = toggleLit(colours.classes, litKeys, colours.classes[index].key, add);
	}

	onMount(() => {
		readTheme();
		void load();
		// Read the colours again once the theme's attribute has changed.
		const stop = theme.subscribe(() => requestAnimationFrame(readTheme));
		const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
		const onMotion = () => (lessMotion = motion.matches);
		onMotion();
		motion.addEventListener('change', onMotion);
		return () => {
			stop();
			motion.removeEventListener('change', onMotion);
		};
	});

	onDestroy(() => {
		gone = true;
		stopFollow();
	});
</script>

<svelte:window onkeydowncapture={pressOnce} />

<svelte:head><title>Taste map · Marquee</title></svelte:head>

<PageHeader title="Taste map" back={{ href: '/taste', label: 'Taste' }}>
	{#if answer?.state === 'ready'}
		<span data-testid="map-status">
			Posters: {answer.points.length} · Built: {formatDay(answer.built_at)}
		</span>
		<span class="more"
			><Button variant="link" size="sm" onclick={() => (details = true)}>Details</Button></span
		>
	{/if}
</PageHeader>

<div class="page">
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
	{:else if !answer}
		<Notice tone="loading" message="Loading…" />
	{:else if answer.state === 'no_profile'}
		<Notice message="No taste profile. Build one on the Taste page." />
	{:else if answer.state === 'too_few'}
		<Notice message="Minimum training posters: 5" />
	{:else if answer.state === 'none'}
		{#if running && job}
			<Notice tone="loading" message={jobLine('Build', job)} />
		{:else if failure}
			<Notice tone="bad" message="Not built: {failure}">
				{#snippet action()}
					<Button size="sm" {busy} onclick={() => build(false)}>Try again</Button>
				{/snippet}
			</Notice>
		{:else}
			<Notice message="Map: Not built · Estimated time: ~1 min">
				{#snippet action()}
					<Button variant="primary" size="sm" {busy} onclick={() => build(false)}>Build map</Button>
				{/snippet}
			</Notice>
		{/if}
		{#if !details}{@render refused()}{/if}
	{:else if colours && ink}
		{#if !answer.current}
			{#if running && job}
				<Notice testid="map-stale" message="Map: Out of date · {jobLine('Rebuild', job)}" />
			{:else if failure}
				<Notice testid="map-stale" tone="bad" message="Map: Out of date · Not rebuilt: {failure}">
					{#snippet action()}
						<Button size="sm" {busy} onclick={() => build(false)}>Try again</Button>
					{/snippet}
				</Notice>
			{:else}
				<Notice testid="map-stale" message="Map: Out of date">
					{#snippet action()}
						<Button size="sm" {busy} onclick={() => build(false)}>Rebuild map</Button>
					{/snippet}
				</Notice>
			{/if}
		{:else if failure}
			<Notice testid="map-job-failed" tone="bad" message="Not rebuilt: {failure}" />
		{/if}
		{#if !details}{@render refused()}{/if}
		<Toolbar testid="map-toolbar">
			<Segmented
				buttons
				label="View"
				value={view}
				options={[
					{ value: '2d', label: '2D' },
					{ value: '3d', label: '3D' }
				]}
				onchange={setView}
			/>
			<Field label="Color by">
				<Select
					value={setting}
					onchange={choose}
					options={SETTINGS.map((s) => {
						const reason = reasons.get(s.key) ?? null;
						return {
							value: s.key,
							label: `${s.label}${s.term ? ` · ${s.term}` : ''}${reason ? ` (${reason})` : ''}`,
							disabled: reason !== null
						};
					})}
					data-testid="colour-by"
				/>
			</Field>
			<div
				class="find"
				onfocusout={(e) => {
					if (!e.currentTarget.contains(e.relatedTarget as Node | null)) findOpen = false;
				}}
			>
				<SearchField
					label="Search by title"
					aria-controls={findOpen && asked ? 'map-find-list' : undefined}
					bind:value={query}
					bind:element={findField}
					oninput={() => (findOpen = true)}
					onkeydown={(e) => {
						if (e.key === 'Enter' && matches.length > 0) {
							e.preventDefault();
							find(matches[0]);
						} else onFindKey(e);
					}}
					data-testid="find-poster"
				/>
				{#if findOpen && asked}
					<div id="map-find-list" class="matches">
						{#if matches.length === 0}
							<p role="status" data-testid="find-none">No matches</p>
						{:else}
							<ul aria-label="Matching posters">
								{#each matches as m (m.exemplar_id)}
									<li>
										<ListButton
											data-testid="find-match"
											onmousedown={(e) => e.preventDefault()}
											onkeydown={onFindKey}
											onclick={() => find(m)}
											>{m.title}{m.year ? ` (${m.year})` : ''}{m.liked
												? ''
												: ' · Disliked'}</ListButton
										>
									</li>
								{/each}
							</ul>
						{/if}
					</div>
				{/if}
			</div>
			{#snippet actions()}
				{#if view === '3d'}
					<!-- The label says On or Off, so it carries no pressed state of its own. -->
					<Button
						disabled={lessMotion}
						title={lessMotion
							? 'Disabled by system reduced-motion setting'
							: 'Slow rotation while idle'}
						onclick={toggleSway}
						data-testid="sway-switch">Rotation: {sway && !lessMotion ? 'On' : 'Off'}</Button
					>
				{/if}
				<Button onclick={() => canvas?.reset()}>Reset view</Button>
			{/snippet}
		</Toolbar>

		<div class="main">
			<div class="left">
				<div class="mapbox">
					<MapCanvas
						bind:this={canvas}
						{points}
						{colours}
						{lit}
						{selected}
						{ink}
						{sway}
						onSelect={select}
					/>
				</div>
				<MapLegend
					classes={colours.classes}
					{lit}
					caption={settingOf(setting).caption}
					disliked={points.some((p) => !p.liked)}
					onToggle={toggle}
					onShowAll={() => (litKeys = null)}
				/>
			</div>
			<MapDetail point={selectedPoint} {byId} {groups} onPick={goTo} onRemoved={removed} />
		</div>
	{/if}
</div>

{#snippet refused()}
	<!-- Said once: in the popup while it is open, else on the page. -->
	{#if jobNote}<Note tone="bad" live testid="map-note">{jobNote}</Note>{/if}
{/snippet}

{#if details && answer}
	<Modal
		label="Map details"
		onClose={() => (details = false)}
		maxWidth="520px"
		testid="map-details-dialog"
	>
		{#snippet head()}
			<ModalHead label="Map details" onClose={() => (details = false)} />
		{/snippet}
		{#snippet footStart()}
			{#if running && job}<span data-testid="map-rebuild-job">{jobLine('Rebuild', job)}</span>{/if}
			{@render refused()}
		{/snippet}
		{#snippet foot()}
			<Button disabled={running} onclick={() => (confirming = true)}>Rebuild map</Button>
		{/snippet}
		<FactList
			ruled
			testid="map-details"
			facts={[
				{
					label: 'Projection',
					value:
						(answer.method === 'umap' ? 'UMAP' : 'PCA') +
						(answer.fallback ? ` · UMAP failed: ${answer.fallback}` : '')
				},
				{
					label: 'Taste profile',
					value:
						answer.profile_id === null
							? 'Previous profile'
							: `${answer.profile_id}${answer.current ? '' : ' (not in use)'}`
				},
				{ label: 'Built', value: formatWhen(answer.built_at) },
				{ label: 'Omitted posters', value: answer.left_out },
				{
					label: 'Blind evaluation',
					value: answer.evaluation
						? `${answer.evaluation.id} · ${formatDay(answer.evaluation.finished_at)}`
						: 'None'
				}
			]}
		/>
	</Modal>
{/if}

<ConfirmDialog
	open={confirming}
	title="Rebuild map?"
	message="Estimated time: ~1 min. Poster positions may change."
	confirmLabel="Rebuild map"
	{busy}
	onConfirm={() => build(true)}
	onCancel={() => (confirming = false)}
/>

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	/* The button's invisible edge is not a gap. */
	.more {
		margin-left: -11px;
	}
	.find {
		position: relative;
		flex: 0 1 280px;
		min-width: 180px;
	}
	.matches {
		position: absolute;
		z-index: var(--z-tip);
		top: calc(100% + var(--space-4));
		left: 0;
		right: 0;
		padding: var(--space-4);
		border: 1px solid var(--line2);
		border-radius: var(--radius);
		background: var(--panel);
		box-shadow: var(--shadow-pop);
		font-size: var(--fs-control);
	}
	.matches ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.matches p {
		margin: 0;
		padding: var(--space-6) var(--space-12);
		color: var(--muted);
	}
	.main {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 300px;
		gap: var(--space-16);
	}
	.left {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		min-width: 0;
	}
	.mapbox {
		height: max(420px, calc(100dvh - 300px));
	}
	@media (max-width: 1000px) {
		.main {
			grid-template-columns: minmax(0, 1fr);
		}
		.mapbox {
			height: max(320px, 60dvh);
		}
	}
	@media (max-width: 480px) {
		.find {
			flex-basis: 100%;
		}
	}
</style>
