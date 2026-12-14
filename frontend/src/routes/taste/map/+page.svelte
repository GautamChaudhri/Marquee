<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { FeedbackResult, Job, MapPoint, TasteMap } from '#lib/api/types.ts';
	import { describeJob, followJob, isFinal } from '#lib/features/jobs/jobs.ts';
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
	import { formatDay, formatWhen } from '#lib/format.ts';
	import { theme } from '#lib/stores/theme.ts';
	import Button from '#lib/ui/Button.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';

	/** The taste map: the posters Marquee learns from, laid out by likeness in 2D or 3D,
	 *  coloured by one chosen fact with a legend that always matches. */
	let answer = $state<TasteMap | null>(null);
	let error = $state<string | null>(null);
	let job = $state<Job | null>(null);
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
	const matches = $derived(
		query.trim().length === 0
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

	async function load() {
		error = null;
		const result = await call(api.GET('/api/taste/map'));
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
				if (isFinal(next.state)) void load();
			},
			(message) => (jobNote = message)
		);
	}

	async function build(fresh: boolean) {
		busy = true;
		jobNote = null;
		const result = await call(api.POST('/api/taste/map', { body: { fresh } }));
		busy = false;
		confirming = false;
		if (!result.ok) {
			jobNote = result.message;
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

	onDestroy(() => stopFollow());
</script>

<svelte:head><title>Taste map · Marquee</title></svelte:head>

<div class="page">
	<header class="head">
		<a class="back" href="/taste">← Taste</a>
		<h1>Taste map</h1>
		{#if answer?.state === 'ready'}
			<p class="status" data-testid="map-status">
				{answer.points.length} posters · built {formatDay(answer.built_at)}
			</p>
			<button class="link" type="button" onclick={() => (details = true)}>Details</button>
		{/if}
	</header>

	{#if error}
		<Notice tone="bad" message="The taste map could not be loaded. {error}">
			{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
		</Notice>
	{:else if !answer}
		<Notice tone="loading" message="Loading the taste map…" />
	{:else if answer.state === 'no_profile'}
		<Notice
			message="There is no taste profile yet. Seed it from your library, and the map can be drawn."
		/>
	{:else if answer.state === 'too_few'}
		<Notice message="The map needs at least 5 posters in the taste profile. It has fewer." />
	{:else if answer.state === 'none'}
		{#if running && job}
			<Notice
				tone="loading"
				message="The map is being drawn. Map job {job.id}: {describeJob(job)}."
			/>
		{:else if job?.state === 'failed'}
			<Notice tone="bad" message="The map could not be drawn: {job.error ?? 'no reason recorded'}.">
				{#snippet action()}<Button {busy} onclick={() => build(false)}>Try again</Button>{/snippet}
			</Notice>
		{:else}
			<Notice message="The map has not been drawn yet. It takes a minute or less.">
				{#snippet action()}<Button variant="primary" {busy} onclick={() => build(false)}
						>Build the map</Button
					>{/snippet}
			</Notice>
		{/if}
		{#if jobNote}<p class="note" role="status">{jobNote}</p>{/if}
	{:else if colours && ink}
		{#if !answer.current}
			<div class="stale" data-testid="map-stale">
				{#if running && job}
					<p class="note">
						Drawn before your latest changes; a new map is being built ({describeJob(
							job
						).toLowerCase()}).
					</p>
				{:else if job?.state === 'failed'}
					<p class="note warn">
						Drawn before your latest changes. The new map could not be drawn: {job.error ??
							'no reason recorded'}.
					</p>
					<Button {busy} onclick={() => build(false)}>Try again</Button>
				{:else}
					<p class="note">Drawn before your latest changes.</p>
					<Button {busy} onclick={() => build(false)}>Draw the new map</Button>
				{/if}
			</div>
			{#if jobNote}<p class="note" role="status">{jobNote}</p>{/if}
		{:else if job?.state === 'failed'}
			<p class="note warn" data-testid="map-job-failed">
				The last rebuild of the map failed: {job.error ?? 'no reason recorded'}.
			</p>
		{/if}
		<div class="toolbar">
			<div class="views" role="group" aria-label="View">
				<button type="button" aria-pressed={view === '2d'} onclick={() => setView('2d')}>2D</button>
				<button type="button" aria-pressed={view === '3d'} onclick={() => setView('3d')}>3D</button>
			</div>
			{#if view === '3d'}
				<!-- The label says On or Off, so it carries no pressed state of its own. -->
				<button
					type="button"
					class="sway"
					class:on={sway && !lessMotion}
					disabled={lessMotion}
					title={lessMotion
						? 'Off because your system asks for reduced motion'
						: 'Rocks the 3D view gently while the map is idle'}
					onclick={toggleSway}
					data-testid="sway-switch">Sway: {sway && !lessMotion ? 'On' : 'Off'}</button
				>
			{/if}
			<label class="colour">
				<span>Colour by</span>
				<select
					class="control"
					value={setting}
					onchange={(e) => choose((e.currentTarget as HTMLSelectElement).value as SettingKey)}
					data-testid="colour-by"
				>
					{#each SETTINGS as s (s.key)}
						{@const reason = reasons.get(s.key)}
						<option value={s.key} disabled={reason !== null}>
							{s.label}{s.term ? ` · ${s.term}` : ''}{reason ? ` (${reason})` : ''}
						</option>
					{/each}
				</select>
			</label>
			<div class="find">
				<input
					class="control"
					type="search"
					placeholder="Find a poster"
					aria-label="Find a poster"
					aria-controls="map-find-list"
					bind:value={query}
					oninput={() => (findOpen = true)}
					onkeydown={(e) => {
						if (e.key === 'Enter' && matches.length > 0) {
							e.preventDefault();
							find(matches[0]);
						} else if (e.key === 'Escape') {
							findOpen = false;
						}
					}}
					onblur={() => setTimeout(() => (findOpen = false), 150)}
					data-testid="find-poster"
				/>
				{#if findOpen && matches.length > 0}
					<ul id="map-find-list" class="matches" aria-label="Matching posters">
						{#each matches as m (m.exemplar_id)}
							<li>
								<button
									type="button"
									data-testid="find-match"
									onmousedown={(e) => e.preventDefault()}
									onclick={() => find(m)}
									>{m.title}{m.year ? ` (${m.year})` : ''}{m.liked ? '' : ' · disliked'}</button
								>
							</li>
						{/each}
					</ul>
				{/if}
			</div>
			<Button onclick={() => canvas?.reset()}>Reset view</Button>
		</div>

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

{#if details && answer}
	<Modal label="About this map" onClose={() => (details = false)} maxWidth="520px">
		<ModalHead label="About this map" onClose={() => (details = false)} />
		<dl class="facts" data-testid="map-details">
			<div>
				<dt><LabelTerm label="How it was laid out" term="projection" size="sm" /></dt>
				<dd>
					{answer.method === 'umap' ? 'UMAP' : 'PCA'}{answer.fallback
						? ` (UMAP failed: ${answer.fallback})`
						: ''}
				</dd>
			</div>
			<div>
				<dt><LabelTerm label="Taste profile" term="profile" size="sm" /></dt>
				<dd>
					{answer.profile_id !== null
						? `Profile ${answer.profile_id}`
						: 'An earlier profile'}{answer.current ? '' : ' (not the one in use)'}
				</dd>
			</div>
			<div>
				<dt><LabelTerm label="Built" size="sm" /></dt>
				<dd>{formatWhen(answer.built_at)}</dd>
			</div>
			<div>
				<dt><LabelTerm label="Left out" term="rows tied to no exemplar" size="sm" /></dt>
				<dd>{answer.left_out}</dd>
			</div>
			<div>
				<dt><LabelTerm label="Landings from" term="blind evaluation" size="sm" /></dt>
				<dd>
					{answer.evaluation
						? `Evaluation ${answer.evaluation.id}, ${formatDay(answer.evaluation.finished_at)}`
						: 'No blind evaluation yet'}
				</dd>
			</div>
		</dl>
		<div class="modal-actions">
			<Button disabled={running} onclick={() => (confirming = true)}>Rebuild map</Button>
			{#if running && job}<span class="muted">Map job {job.id}: {describeJob(job)}</span>{/if}
		</div>
	</Modal>
{/if}

<ConfirmDialog
	open={confirming}
	title="Rebuild the map?"
	message="The map will be drawn again from scratch, not from the one you have now, so the posters may land in new places. It takes a minute or less."
	confirmLabel="Rebuild map"
	{busy}
	onConfirm={() => build(true)}
	onCancel={() => (confirming = false)}
/>

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: 20px;
		max-width: 1440px;
	}
	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 8px 18px;
	}
	.back {
		color: var(--muted);
		font-size: 13px;
	}
	.back:hover {
		color: var(--text);
	}
	h1 {
		margin: 0;
		font-size: 20px;
		font-weight: 600;
	}
	.status {
		margin: 0;
		color: var(--muted);
		font-size: 13.5px;
	}
	.link {
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font-size: 13px;
	}
	.link:hover {
		text-decoration: underline;
	}
	.note {
		margin: 0;
		color: var(--muted);
		font-size: 13px;
	}
	.warn {
		color: var(--warn-copy);
	}
	.stale {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 14px;
	}
	.toolbar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 10px 14px;
	}
	.views {
		display: inline-flex;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		overflow: hidden;
	}
	.views button {
		min-height: 32px;
		padding: 0 16px;
		border: 0;
		background: var(--panel);
		color: var(--muted);
		font-size: 13px;
	}
	.views button[aria-pressed='true'] {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.sway {
		min-height: 32px;
		padding: 0 16px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: var(--panel);
		color: var(--muted);
		font-size: 13px;
	}
	.sway.on {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.sway:disabled {
		cursor: not-allowed;
		opacity: 0.6;
	}
	.colour {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		color: var(--muted);
		font-size: 13px;
	}
	.find {
		position: relative;
		/* Narrow enough to leave room for Reset view on one line at 1100 px with Sway shown. */
		flex: 1 1 160px;
		max-width: 320px;
	}
	.find input {
		width: 100%;
	}
	.matches {
		position: absolute;
		z-index: 5;
		top: calc(100% + 4px);
		left: 0;
		right: 0;
		margin: 0;
		padding: 4px;
		list-style: none;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel);
		box-shadow: 0 8px 24px var(--shadow);
	}
	.matches button {
		display: block;
		width: 100%;
		padding: 6px 8px;
		border: 0;
		border-radius: 5px;
		background: none;
		text-align: left;
		font-size: 13px;
	}
	.matches button:hover {
		background: var(--panel2);
	}
	.main {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 300px;
		gap: 20px;
		align-items: start;
	}
	.left {
		display: flex;
		flex-direction: column;
		gap: 18px;
		min-width: 0;
	}
	.mapbox {
		height: max(420px, calc(100dvh - 300px));
	}
	.facts {
		margin: 18px 0 0;
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.facts dd {
		margin: 4px 0 0;
		font-size: 13.5px;
	}
	.modal-actions {
		margin-top: 22px;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px;
	}
	.muted {
		color: var(--muted);
		font-size: 13px;
	}
	@media (max-width: 900px) {
		.main {
			grid-template-columns: minmax(0, 1fr);
		}
		.mapbox {
			height: max(320px, 60dvh);
		}
	}
</style>
