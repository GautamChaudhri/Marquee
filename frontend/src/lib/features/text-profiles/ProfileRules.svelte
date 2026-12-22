<script lang="ts">
	/** One text profile's rules: its name and, for each element, the element's measured
	 *  reliability and the rule. A built-in reads as text; a custom profile (`draft`) is a
	 *  form, its name a field and each rule a segmented control. */
	import type { TextElement, TextProfile, TextRule } from '#lib/api/types.ts';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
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

	function setRule(key: ElementKey, rule: TextRule) {
		if (draft) draft.rules = { ...draft.rules, [key]: rule };
	}
</script>

<div class="rules" data-testid="profile-rules">
	<div class="name">
		{#if draft}
			<input
				class="entry"
				class:invalid={!!nameError}
				type="text"
				aria-label="Profile name"
				aria-invalid={nameError ? 'true' : undefined}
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
	}
	.name {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
		min-height: 34px;
		margin-bottom: 14px;
	}
	.title {
		margin: 0;
		font-size: 15px;
		font-weight: 600;
	}
	.note {
		font-size: 12.5px;
		color: var(--muted);
		font-variant-numeric: tabular-nums;
	}
	.entry {
		width: min(260px, 100%);
		height: 34px;
		padding: 0 10px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--ink);
		color: var(--text);
		font: inherit;
		font-size: 13.5px;
	}
	.entry::placeholder {
		color: var(--muted);
	}
	.entry:focus-visible {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.entry.invalid {
		border-color: var(--bad);
	}
	.err {
		color: var(--bad);
		font-size: 13px;
	}

	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 96px 238px;
		align-items: center;
		gap: 12px;
		padding: 8px 0;
		border-top: 1px solid var(--line);
	}
	.row.head {
		padding-top: 0;
		border-top: 0;
		font-size: 12px;
		color: var(--muted);
	}
	.rel-head {
		display: inline-flex;
		align-items: center;
		gap: 5px;
	}
	.element {
		display: flex;
		flex-direction: column;
		font-size: 13.5px;
	}
	.hint {
		font-size: 12px;
		color: var(--muted);
	}
	.meter-wrap {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.meter {
		width: 38px;
		height: 5px;
		border-radius: 3px;
		background: var(--line2);
		overflow: hidden;
	}
	.fill {
		display: block;
		height: 100%;
		border-radius: 3px;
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
		font-size: 12.5px;
		font-variant-numeric: tabular-nums;
	}
	.faint {
		font-size: 12px;
		color: var(--muted);
	}
	.rule {
		justify-self: start;
	}
	.word {
		font-size: 13px;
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

	/* A phone: each element on one line with its reliability, its rule beneath. */
	@media (max-width: 560px) {
		.row {
			grid-template-columns: minmax(0, 1fr) auto;
			row-gap: 8px;
		}
		.row.head span:last-child {
			display: none;
		}
		.rule {
			grid-column: 1 / -1;
			justify-self: start;
		}
	}
</style>
