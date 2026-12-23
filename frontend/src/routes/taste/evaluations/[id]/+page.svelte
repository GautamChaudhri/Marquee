<script lang="ts">
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import { api, call } from '#lib/api/client.ts';
	import type { Evaluation, EvaluationResult } from '#lib/api/types.ts';
	import {
		chosenLine,
		outcomeBadge,
		progressLine,
		stateLine
	} from '#lib/features/taste/evaluation.ts';
	import OutcomeBar from '#lib/features/taste/OutcomeBar.svelte';
	import { formatWhen } from '#lib/format.ts';
	import { pressOnce } from '#lib/heldKey.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import Field from '#lib/ui/Field.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import Select from '#lib/ui/Select.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	/** One blind evaluation: where every library poster placed as the outcome bar, then a movie
	 *  per card with your poster, the top pick, and one badge for what happened. */
	const PAGE_SIZE = 50;
	type Outcome = EvaluationResult['outcome'];
	type Source = 'seed' | 'feedback';

	const evaluationId = $derived(Number(page.params.id));
	let item = $state<Evaluation | null>(null);
	let itemError = $state<{ text: string; unknown: boolean } | null>(null);
	let outcome = $state<Outcome | ''>('');
	let source = $state<Source | ''>('');
	let pageNo = $state(1);
	let rows = $state<EvaluationResult[] | null>(null);
	let total = $state(0);
	let error = $state<string | null>(null);
	let loading = $state(false);
	const scorer = $derived(
		item ? `${item.scorer.charAt(0).toUpperCase()}${item.scorer.slice(1)}` : ''
	);
	const pages = $derived(Math.max(1, Math.ceil(total / PAGE_SIZE)));

	async function loadItem(id: number) {
		itemError = null;
		const result = await call(
			api.GET('/api/taste/evaluations/{evaluation_id}', {
				params: { path: { evaluation_id: id } }
			})
		);
		if (id !== evaluationId) return;
		if (!result.ok) {
			itemError =
				result.status === 404
					? { text: 'Blind evaluation not found', unknown: true }
					: { text: `Failed to load: ${result.message}`, unknown: false };
			return;
		}
		item = result.data;
	}

	async function loadRows(id: number, o: Outcome | '', s: Source | '', n: number) {
		loading = true;
		error = null;
		const result = await call(
			api.GET('/api/taste/evaluations/{evaluation_id}/results', {
				params: {
					path: { evaluation_id: id },
					query: {
						...(o ? { outcome: o } : {}),
						...(s ? { source: s } : {}),
						page: n,
						page_size: PAGE_SIZE
					}
				}
			})
		);
		if (id !== evaluationId || o !== outcome || s !== source || n !== pageNo) return;
		loading = false;
		if (!result.ok) {
			error = result.message;
			return;
		}
		rows = result.data.items;
		total = result.data.total;
	}

	// Another evaluation: nothing said of the last one stays, its filters included.
	$effect(() => {
		const id = evaluationId;
		untrack(() => {
			item = null;
			rows = null;
			total = 0;
			outcome = '';
			source = '';
			pageNo = 1;
			void loadItem(id);
		});
	});
	$effect(() => {
		void loadRows(evaluationId, outcome, source, pageNo);
	});
</script>

<svelte:window onkeydowncapture={pressOnce} />

<svelte:head><title>Blind evaluation · Marquee</title></svelte:head>

<PageHeader
	title={item ? `Blind evaluation ${item.id}` : null}
	back={{ href: '/taste', label: 'Taste' }}
>
	{#if item}
		<span data-testid="evaluation-facts">
			{formatWhen(item.created_at)} · Movies: {item.queued} · Scorer: {scorer} · Profile:
			<code title={item.profile_sha256}>{item.profile_sha256.slice(0, 12)}</code>
		</span>
	{/if}
</PageHeader>

{#if itemError}
	<Notice
		tone="bad"
		message={itemError.text}
		onRetry={itemError.unknown ? undefined : () => void loadItem(evaluationId)}
	/>
{:else if !item}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="page">
		<Card pad="even" aria-label="Placement of your posters" testid="evaluation-summary">
			{#if item.state === 'running'}
				<div class="line"><Note live>{progressLine(item)}</Note></div>
			{/if}
			{#if stateLine(item)}<div class="line"><Note tone="warn">{stateLine(item)}</Note></div>{/if}
			<OutcomeBar tally={item.summary.seed} table fill />
			{#if item.summary.feedback.evaluated > 0}
				<p class="chosen" data-testid="evaluation-feedback">{chosenLine(item.summary.feedback)}</p>
			{/if}
		</Card>

		<Toolbar testid="evaluation-filters">
			<Field label="Outcome">
				<Select
					bind:value={outcome}
					onchange={() => (pageNo = 1)}
					options={[
						{ value: '', label: 'Any' },
						{ value: 'ranked', label: 'Ranked' },
						{ value: 'gated', label: 'Rejected' },
						{ value: 'not_offered', label: 'Not offered' },
						{ value: 'failed', label: 'Failed' }
					]}
				/>
			</Field>
			<Field label="Learned from">
				<Select
					bind:value={source}
					onchange={() => (pageNo = 1)}
					options={[
						{ value: '', label: 'Any' },
						{ value: 'seed', label: 'Library' },
						{ value: 'feedback', label: 'Answer' }
					]}
				/>
			</Field>
			{#snippet actions()}
				{#if rows !== null}<span class="count" data-testid="result-count">Movies: {total}</span
					>{/if}
			{/snippet}
		</Toolbar>

		{#if error}
			<Notice
				tone="bad"
				message="Failed to load: {error}"
				onRetry={() => void loadRows(evaluationId, outcome, source, pageNo)}
			/>
		{:else if rows === null}
			<Notice tone="loading" message="Loading…" />
		{:else if rows.length === 0}
			<Notice message={outcome || source ? 'No matches' : 'No results'} />
		{:else}
			<ul class="rows" aria-busy={loading}>
				{#each rows as row (row.movie_id)}
					{@const badge = outcomeBadge(row)}
					<Card as="li" pad="none" testid="evaluation-result">
						<div class="result">
							<figure>
								{#if row.exemplar_image_url}
									<img
										src={row.exemplar_image_url}
										alt="Your poster of {row.title}"
										loading="lazy"
									/>
								{:else}<PosterPlaceholder small />{/if}
								<figcaption>Your poster</figcaption>
							</figure>
							<figure>
								{#if row.pick_image_url}
									<img src={row.pick_image_url} alt="Top pick for {row.title}" loading="lazy" />
								{:else}<PosterPlaceholder small />{/if}
								<figcaption>Top pick</figcaption>
							</figure>
							<div class="text">
								<a class="title" href="/movies/{row.movie_id}"
									>{row.title} <span class="year">{row.year ?? ''}</span></a
								>
								<span class="outcome">
									<Badge wrap token={badge.token} title={badge.title} testid="outcome-badge"
										>{badge.label}</Badge
									>
									{#if row.exemplar_source === 'feedback'}<Badge>Answer</Badge>{/if}
								</span>
								{#if badge.note}<span class="meta">{badge.note}</span>{/if}
								{#if row.matched_by}
									<span class="meta">
										Matched by: {row.matched_by === 'file'
											? 'File'
											: `Similarity${row.match_cosine != null ? ` (${row.match_cosine.toFixed(2)})` : ''}`}
									</span>
								{/if}
								{#if row.run_id}
									<span><TextLink href="/review/{row.run_id}">Run {row.run_id}</TextLink></span>
								{:else}
									<span class="meta">Run: Replaced</span>
								{/if}
							</div>
						</div>
					</Card>
				{/each}
			</ul>
			{#if pages > 1}
				<nav class="pager" aria-label="Result pages">
					<Button disabled={pageNo <= 1 || loading} onclick={() => (pageNo -= 1)}>Previous</Button>
					<span>Page {pageNo} of {pages}</span>
					<Button disabled={pageNo >= pages || loading} onclick={() => (pageNo += 1)}>Next</Button>
				</nav>
			{/if}
		{/if}
	</div>
{/if}

<style>
	.page {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	code {
		font-family: var(--font-mono);
		font-size: var(--fs-note);
	}
	.line {
		margin-bottom: var(--space-8);
	}
	.chosen {
		margin: var(--space-12) 0 0;
		color: var(--muted);
		font-size: var(--fs-control);
	}
	/* As tall as the filters beside it, so its words stand on their line. */
	.count {
		display: inline-flex;
		align-items: center;
		min-height: var(--control-h);
		color: var(--muted);
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
	}
	.rows {
		list-style: none;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(100%, 420px), 1fr));
		gap: var(--space-12);
		margin: 0;
		padding: 0;
	}
	.result {
		display: grid;
		grid-template-columns: 84px 84px minmax(0, 1fr);
		gap: var(--space-12);
		padding: var(--space-12);
	}
	figure {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin: 0;
	}
	img {
		width: 100%;
		aspect-ratio: 2 / 3;
		object-fit: cover;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	figcaption {
		color: var(--muted);
		font-size: var(--fs-count);
		text-align: center;
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		min-width: 0;
		font-size: var(--fs-control);
	}
	.title {
		color: var(--text);
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.title:hover {
		text-decoration: underline;
	}
	.year,
	.meta {
		color: var(--muted);
		font-weight: 400;
	}
	.outcome {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-6);
	}
	.pager {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-12);
		color: var(--muted);
		font-size: var(--fs-control);
		font-variant-numeric: tabular-nums;
	}
	@media (max-width: 480px) {
		.result {
			grid-template-columns: 64px 64px minmax(0, 1fr);
		}
	}
</style>
