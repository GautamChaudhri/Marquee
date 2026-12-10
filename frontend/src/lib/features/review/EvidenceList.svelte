<script lang="ts">
	import type { CandidateEvidence } from '#lib/api/types.ts';
	import { boxesOf, regionKind } from './evidence';
	import { drawnKinds } from './rejected';

	/** One candidate's evidence in words: the short reason, the sentence, the lines, what the
	 *  reader read, and what the run's record did not keep. Everything shown comes from the
	 *  API's answer. `legend` adds the key to the boxes drawn over the picture. */
	let {
		evidence,
		legend = false,
		onShow
	}: {
		evidence: CandidateEvidence;
		legend?: boolean;
		/** Preview another candidate of the run: the one a duplicate was the same as. */
		onShow?: (candidateId: number) => void;
	} = $props();

	const percent = (value: number | null) => (value === null ? '' : `${Math.round(value * 100)}%`);
	const kinds = $derived(drawnKinds(boxesOf(evidence)));
	const boxed = $derived(kinds.title || kinds.counted || kinds.uncounted || kinds.text);
</script>

<div class="evidence" data-testid="evidence">
	<div class="tagline">
		<span class="tag" data-testid="evidence-tag">{evidence.reason ?? evidence.heading}</span>
		{#if evidence.reason && evidence.reason !== evidence.heading}
			<span class="section">{evidence.heading}</span>
		{/if}
	</div>
	{#if evidence.sentence}
		<p class="sentence" data-testid="evidence-sentence">{evidence.sentence}</p>
	{/if}

	{#if evidence.lines.length > 0}
		<dl class="lines" data-testid="evidence-lines">
			{#each evidence.lines as line, i (i)}
				<div>
					<dt>{line.label}</dt>
					<dd>{line.value}</dd>
				</div>
			{/each}
		</dl>
	{/if}

	{#if evidence.same_as !== null && onShow}
		{@const same = evidence.same_as}
		<button class="link" type="button" onclick={() => onShow(same)}>Show the poster kept</button>
	{/if}

	{#if evidence.regions.length > 0}
		<div class="read">
			<p class="subhead">What the reader read</p>
			<ul data-testid="evidence-regions">
				{#each evidence.regions as region, i (i)}
					{@const kind = regionKind(region)}
					<li class={kind}>
						<span class="swatch" aria-hidden="true"></span>
						<span class="text">“{region.text}”</span>
						<span class="kind">{region.kind}</span>
						{#if region.confidence !== null}
							<span class="conf" title="How sure the reader was">{percent(region.confidence)}</span>
						{/if}
						{#if region.counted}<span class="counts">Counted against it</span>{/if}
						{#if region.note}<span class="note">{region.note}</span>{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}

	{#if legend && boxed}
		<p class="legend" data-testid="evidence-legend">
			{#if kinds.title}
				<span class="key title"><span class="swatch" aria-hidden="true"></span>Title</span>
			{/if}
			{#if kinds.counted}
				<span class="key counted"
					><span class="swatch" aria-hidden="true"></span>Other text, counted against it</span
				>
			{/if}
			{#if kinds.uncounted}
				<span class="key uncounted"
					><span class="swatch" aria-hidden="true"></span>Other text, not counted</span
				>
			{/if}
			{#if kinds.text}
				<span class="key text"><span class="swatch" aria-hidden="true"></span>Other text</span>
			{/if}
		</p>
	{/if}
	{#if evidence.drawable_note}
		<p class="muted" data-testid="evidence-undrawable">{evidence.drawable_note}</p>
	{/if}
	{#if evidence.missing.length > 0}
		<div class="missing" data-testid="evidence-missing">
			<p class="subhead">Not in the run’s record</p>
			<ul>
				{#each evidence.missing as item, i (i)}<li>{item}</li>{/each}
			</ul>
		</div>
	{/if}
</div>

<style>
	.evidence {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
	}
	.tagline {
		display: flex;
		align-items: baseline;
		flex-wrap: wrap;
		gap: 8px;
	}
	.tag {
		padding: 3px 10px;
		border-radius: var(--radius-pill);
		background: var(--gold-soft);
		border: 1px solid var(--gold-deep);
		color: var(--gold-copy);
		font-size: 12.5px;
		font-weight: 650;
	}
	.section {
		color: var(--muted);
		font-size: 12.5px;
	}
	.sentence {
		margin: 0;
		font-size: 14px;
		line-height: 1.5;
		overflow-wrap: anywhere;
	}
	.lines {
		margin: 0;
		display: grid;
		gap: 5px;
		font-size: 12.5px;
	}
	.lines div {
		display: grid;
		grid-template-columns: minmax(96px, max-content) minmax(0, 1fr);
		gap: 12px;
	}
	dt {
		color: var(--muted);
	}
	dd {
		margin: 0;
		overflow-wrap: anywhere;
		font-variant-numeric: tabular-nums;
	}
	.subhead {
		margin: 0 0 6px;
		font-size: 12.5px;
		color: var(--muted);
		font-weight: 600;
	}
	.read ul,
	.missing ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 5px;
		font-size: 12.5px;
	}
	.read li {
		display: flex;
		align-items: baseline;
		flex-wrap: wrap;
		gap: 4px 8px;
	}
	.text {
		overflow-wrap: anywhere;
	}
	.kind,
	.conf,
	.note {
		color: var(--muted);
	}
	.conf {
		font-variant-numeric: tabular-nums;
	}
	.counts {
		color: var(--ocr-other);
		font-weight: 600;
	}
	.swatch {
		display: inline-block;
		flex: none;
		width: 10px;
		height: 10px;
		border-radius: 2px;
		border: 2px solid var(--ocr-other);
		align-self: center;
	}
	.title .swatch {
		border-color: var(--ocr-title);
		background: color-mix(in srgb, var(--ocr-title) 25%, transparent);
	}
	.counted .swatch {
		background: color-mix(in srgb, var(--ocr-other) 30%, transparent);
	}
	.uncounted .swatch {
		border-style: dashed;
	}
	.legend {
		margin: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 6px 14px;
		color: var(--muted);
		font-size: 12px;
	}
	.key {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.muted {
		margin: 0;
		color: var(--muted);
		font-size: 12.5px;
	}
	.missing li {
		color: var(--faint);
	}
	.link {
		align-self: flex-start;
		padding: 0;
		border: 0;
		background: none;
		color: var(--gold-copy);
		font-size: 12.5px;
		cursor: pointer;
		text-decoration: underline;
	}
</style>
