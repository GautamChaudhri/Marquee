<script lang="ts">
	import type { CandidateEvidence } from '#lib/api/types.ts';
	import { KIND_LABELS, kindsInUse, regionKind } from './evidence';

	/** One candidate's evidence in words. For a removed poster: one badge, the name of the
	 *  section it is in (as on the Rejected tab); under it the sentence (which says which case
	 *  of the section it is), the reason's own lines, then the text the reader detected. For
	 *  a ranked poster, whose score the page shows beside it: the detected text alone. Then
	 *  what the run's record did not keep. Everything shown comes from the API's answer.
	 *
	 *  The swatch beside each piece of text says what it is (the title, counted against the
	 *  poster, or not) and is the key to the boxes drawn over the picture; a legend names the
	 *  swatches when the list uses more than one kind. What the text adds up to (other text:
	 *  how many counted, how many are allowed) is one row under the list. */
	let {
		evidence,
		onShow
	}: {
		evidence: CandidateEvidence;
		/** Preview another candidate of the run: the one a duplicate was the same as. */
		onShow?: (candidateId: number) => void;
	} = $props();

	const percent = (value: number | null) => (value === null ? '' : `${Math.round(value * 100)}%`);
	const ranked = $derived(evidence.group === 'ranked');
	const kinds = $derived(kindsInUse(evidence.regions));
</script>

{#snippet lines()}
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
{/snippet}

{#snippet regions()}
	{#if evidence.regions.length > 0 || evidence.text_summary.length > 0}
		<div class="detected">
			<p class="subhead">Detected text</p>
			{#if kinds.length > 1}
				<ul class="legend" aria-label="What the swatches mean" data-testid="evidence-legend">
					{#each kinds as kind (kind)}
						<li class={kind}><span class="swatch" aria-hidden="true"></span>{KIND_LABELS[kind]}</li>
					{/each}
				</ul>
			{/if}
			{#if evidence.regions.length > 0}
				<ul class="read" aria-label="Detected text" data-testid="evidence-regions">
					{#each evidence.regions as region, i (i)}
						{@const kind = regionKind(region)}
						<li class={kind} data-kind={kind}>
							<span class="swatch" role="img" aria-label={KIND_LABELS[kind]}></span>
							<span class="text">“{region.text}”</span>
							<span class="meta" data-testid="region-meta">
								<span class="kind">{region.kind}</span>
								{#if region.confidence !== null}
									<span class="conf" title="How sure the reader was"
										>{percent(region.confidence)}</span
									>
								{/if}
							</span>
							{#if region.note}<span class="note">{region.note}</span>{/if}
						</li>
					{/each}
				</ul>
			{/if}
			{#if evidence.text_summary.length > 0}
				<p class="summary" data-testid="evidence-summary">
					{#each evidence.text_summary as line, i (i)}
						<span class="item"
							><span class="term">{line.label}:</span> <span class="value">{line.value}</span></span
						>
					{/each}
				</p>
			{/if}
		</div>
	{/if}
{/snippet}

<div class="evidence" data-testid="evidence">
	{#if ranked}
		{@render regions()}
		{@render lines()}
	{:else}
		<div class="tagline">
			<span class="tag" data-testid="evidence-tag">{evidence.heading}</span>
		</div>
		{#if evidence.sentence}
			<p class="sentence" data-testid="evidence-sentence">{evidence.sentence}</p>
		{/if}
		{@render lines()}
		{#if evidence.same_as !== null && onShow}
			{@const same = evidence.same_as}
			<button class="link" type="button" onclick={() => onShow(same)}>Show the poster kept</button>
		{/if}
		{@render regions()}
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
	/* The badge alone on its line; the sentence under it. */
	.tagline {
		display: flex;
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
	.missing ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 5px;
		font-size: 12.5px;
	}
	/* What each swatch means, when the list uses more than one kind. */
	.legend {
		list-style: none;
		margin: 0 0 8px;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 4px 14px;
		font-size: 12px;
		color: var(--muted);
	}
	.legend li {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	/* Two columns where there is room for two, filled down the first and then the second, so
	 * the list still reads top to bottom; one column on a narrow screen. A row never breaks
	 * across the columns. */
	.read {
		list-style: none;
		margin: 0;
		padding: 0;
		columns: 2 180px;
		column-gap: 24px;
		font-size: 12.5px;
	}
	/* One row: the swatch, the text, then its kind and percentage together on the text's first
	 * line, right after the text when it fits; a long text wraps in its own column and the kind
	 * and percentage stay on the first line at its right. A note goes under the text. */
	.read li {
		display: grid;
		/* The last column takes what is left, so a note under the text can use the whole row. */
		grid-template-columns: 10px minmax(0, max-content) auto 1fr;
		align-items: baseline;
		column-gap: 8px;
		break-inside: avoid;
		padding-bottom: 5px;
	}
	.read li .swatch {
		align-self: start;
		margin-top: 4px;
	}
	.meta {
		display: inline-flex;
		gap: 8px;
		white-space: nowrap;
	}
	/* Under the text, across the row; it takes no part in sizing the columns, so a long note
	 * never pushes the kind and percentage away from a short text. */
	.read .note {
		grid-column: 2 / -1;
		width: 0;
		min-width: 100%;
	}
	/* One row: "Counted: 2 · Allowed: 0", the dot drawn between the items. */
	.summary {
		margin: 6px 0 0;
		display: flex;
		flex-wrap: wrap;
		font-size: 12.5px;
	}
	.summary .item + .item::before {
		content: '·';
		margin: 0 8px;
		color: var(--muted);
	}
	.summary .term {
		color: var(--muted);
	}
	.summary .value {
		font-variant-numeric: tabular-nums;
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
		border-color: var(--ocr-uncounted);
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
