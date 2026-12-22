<script lang="ts">
	/** One text profile's rules: its name and, for each element, the element's measured
	 *  reliability and the rule. A built-in reads as text; a custom profile (`draft`) is a
	 *  form, its name a field and each rule a segmented control. */
	import type { TextElement, TextProfile, TextRule } from '#lib/api/types.ts';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import {
		ELEMENT_HINTS,
		ELEMENT_LABELS,
		NAME_MAX,
		NAME_PLACEHOLDER,
		percent,
		RELIABILITY_TIP,
		reliabilityTone,
		reliabilityWords,
		RULE_LABELS,
		rulesOf,
		type Draft,
		type ElementKey
	} from './textProfiles.ts';

	let {
		profile,
		draft = $bindable(null),
		elements,
		nameError = null,
		note = null
	}: {
		/** The saved profile shown; null for a new one not yet saved. */
		profile: TextProfile | null;
		/** The form, for a custom profile or a new one; null for a built-in. */
		draft?: Draft | null;
		elements: readonly TextElement[];
		nameError?: string | null;
		/** A line beside a read-only profile's name (the movie popup says whose it is). */
		note?: string | null;
	} = $props();

	const uid = $props.id();
	const rules = $derived(draft?.rules ?? profile?.rules ?? null);
	const options = (element: TextElement) =>
		rulesOf(element).map((rule) => ({ value: rule, label: RULE_LABELS[rule] }));

	let nameField = $state<HTMLInputElement | null>(null);
	/** Put the cursor in the name field, scrolled to where it is seen. */
	export function focusName() {
		nameField?.focus();
	}

	function setRule(key: ElementKey, rule: TextRule) {
		if (draft) draft.rules = { ...draft.rules, [key]: rule };
	}
</script>

<div class="rules" data-testid="profile-rules">
	<div class="name">
		{#if draft}
			<TextField
				bind:element={nameField}
				width="260px"
				invalid={!!nameError}
				aria-label="Profile name"
				aria-describedby={nameError ? `${uid}-err` : undefined}
				maxlength={NAME_MAX}
				placeholder={NAME_PLACEHOLDER}
				bind:value={draft.name}
				data-testid="profile-name"
			/>
			{#if nameError}
				<span class="err" id="{uid}-err" role="alert" data-testid="name-error">{nameError}</span>
			{/if}
		{:else if profile}
			<h3 class="title" data-testid="profile-title">{profile.name}</h3>
			{#if note}<span class="note" data-testid="profile-note">{note}</span>{/if}
			{#if profile.reliability}
				<span class="note" data-testid="profile-reliability"
					>Reliability: {percent(profile.reliability)}%</span
				>
			{/if}
		{/if}
	</div>

	<div class="table" role="table" aria-label="Rules">
		<div class="row head" role="row">
			<span role="columnheader">Element</span>
			<span role="columnheader" class="rel-head"
				>Reliability <InfoTip label="About reliability" text={RELIABILITY_TIP} span /></span
			>
			<span role="columnheader">Rule</span>
		</div>
		{#if rules}
			{#each elements as element (element.key)}
				{@const rule = rules[element.key]}
				<div class="row" role="row" data-testid="rule-{element.key}">
					<span class="element" role="cell" id="{uid}-{element.key}">
						{ELEMENT_LABELS[element.key]}
						{#if ELEMENT_HINTS[element.key]}<span class="hint">{ELEMENT_HINTS[element.key]}</span
							>{/if}
					</span>
					<span class="rel" role="cell">
						{#if element.reliability}
							{@const found = element.reliability}
							<span
								class="meter-wrap"
								role="img"
								aria-label={reliabilityWords(found)}
								title={reliabilityWords(found)}
							>
								<span class="meter" aria-hidden="true"
									><span class="fill {reliabilityTone(found)}" style:width="{percent(found)}%"
									></span></span
								>
								<span class="pct" aria-hidden="true">{percent(found)}%</span>
							</span>
						{:else if element.key !== 'title'}
							<span class="faint">Not measured</span>
						{/if}
					</span>
					<span class="rule" role="cell">
						{#if draft}
							<Segmented
								name="{uid}-{element.key}"
								labelledby="{uid}-{element.key}"
								small
								options={options(element)}
								value={rule}
								onchange={(next) => setRule(element.key, next)}
								testid="rule-{element.key}-seg"
							/>
						{:else}
							<span class="word {rule}">{RULE_LABELS[rule]}</span>
						{/if}
					</span>
				</div>
			{/each}
		{/if}
	</div>
</div>

<style>
	.rules {
		position: relative;
		min-width: 0;
		container: rules / inline-size;
	}
	/* As tall with a name as with its field, so the table does not move between profiles. */
	.name {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-12);
		min-height: var(--control-h);
		margin-bottom: var(--space-16);
	}
	.title {
		margin: 0;
		font-size: var(--fs-card);
		font-weight: 600;
	}
	.note {
		font-size: var(--fs-note);
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.err {
		color: var(--bad);
		font-size: var(--fs-note);
	}

	/* One grid for every row, so the last column is as wide as its widest choice. */
	.table {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(96px, max-content) minmax(238px, max-content);
		column-gap: var(--space-12);
	}
	.row {
		grid-column: 1 / -1;
		display: grid;
		grid-template-columns: subgrid;
		align-items: center;
		padding: var(--space-8) 0;
		border-top: 1px solid var(--line);
	}
	.row.head {
		padding-top: 0;
		border-top: 0;
		font-size: var(--fs-note);
		color: var(--muted);
	}
	.rel-head {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
	}
	.element {
		display: flex;
		flex-direction: column;
		font-size: var(--fs-control);
	}
	.hint {
		font-size: var(--fs-note);
		color: var(--muted);
	}
	.meter-wrap {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
	}
	.meter {
		width: 38px;
		height: 5px;
		border-radius: var(--radius-pill);
		background: var(--line2);
		overflow: hidden;
	}
	.fill {
		display: block;
		height: 100%;
		border-radius: var(--radius-pill);
	}
	.fill.good {
		background: var(--good);
	}
	.fill.warn {
		background: var(--warn);
	}
	.fill.low {
		background: var(--low);
	}
	.pct {
		font-size: var(--fs-note);
		font-variant-numeric: tabular-nums;
	}
	.faint {
		font-size: var(--fs-note);
		color: var(--muted);
	}
	/* A rule in words takes the room of one that can be changed. */
	.rule {
		display: flex;
		align-items: center;
		min-height: var(--control-h-sm);
	}
	.word {
		font-size: var(--fs-control);
	}
	.word.required {
		color: var(--gold-copy);
		font-weight: 600;
	}
	.word.optional {
		color: var(--text);
	}
	.word.not_allowed {
		color: var(--muted);
	}

	/* Narrow: each element on one line with its reliability, its rule beneath. */
	@container rules (max-width: 480px) {
		.table {
			grid-template-columns: minmax(0, 1fr) auto;
		}
		.row {
			row-gap: var(--space-8);
		}
		.row.head span:last-child {
			display: none;
		}
		.rel,
		.rel-head {
			justify-self: end;
		}
		.rule {
			grid-column: 1 / -1;
		}
	}
</style>
