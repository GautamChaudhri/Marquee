<script lang="ts">
	/** The "Poster file name" row: the three choices, a pattern field for Custom, and an
	 *  example. The Automation tab and the setup page's Posters step both use it; each saves
	 *  `pattern` its own way. `reset()` shows a pattern from the server again (after a load,
	 *  a save, or a revert), choosing the matching preset. */
	import { tick, untrack } from 'svelte';
	import Button from '#lib/ui/Button.svelte';
	import {
		insertToken,
		POSTER_EXTENSION,
		POSTER_NAME_CHOICES,
		POSTER_PRESETS,
		POSTER_TOKEN,
		posterExample,
		posterNameMode,
		posterPatternProblem,
		type PosterNameMode
	} from './settings.ts';

	let {
		pattern = $bindable(),
		exampleMovieFile = null
	}: {
		pattern: string;
		/** A movie file of the library, for the example; null shows a made-up one. */
		exampleMovieFile?: string | null;
	} = $props();

	let mode = $state<PosterNameMode>(untrack(() => posterNameMode(pattern)));
	let custom = $state(untrack(() => pattern));
	let customInput = $state<HTMLInputElement | null>(null);

	const problem = $derived(posterPatternProblem(pattern));
	const example = $derived(posterExample(pattern, exampleMovieFile));

	export function reset(value: string) {
		mode = posterNameMode(value);
		custom = value;
	}

	/** A preset sets the pattern; Custom keeps the pattern in effect in the field, to edit. */
	async function choose(next: PosterNameMode) {
		mode = next;
		if (next === 'custom') {
			custom = pattern;
			await tick();
			customInput?.focus();
		} else {
			pattern = POSTER_PRESETS[next];
		}
	}

	function typed(value: string) {
		custom = value;
		pattern = value;
	}

	async function insert() {
		const at = customInput?.selectionStart ?? custom.length;
		const next = insertToken(custom, at);
		custom = next.value;
		pattern = custom;
		await tick();
		customInput?.focus();
		customInput?.setSelectionRange(next.cursor, next.cursor);
	}
</script>

<div class="st-row" data-testid="poster-name-row">
	<span class="st-label" id="poster-name-label">Poster file name</span>
	<div class="st-value">
		<div class="seg" role="radiogroup" aria-labelledby="poster-name-label">
			{#each POSTER_NAME_CHOICES as choice (choice.mode)}
				<label class:on={mode === choice.mode}>
					<input
						type="radio"
						name="poster-name"
						value={choice.mode}
						checked={mode === choice.mode}
						onchange={() => choose(choice.mode)}
						data-testid="poster-name-{choice.mode}"
					/>
					{choice.label}
				</label>
			{/each}
		</div>
		{#if mode === 'custom'}
			<div class="pattern">
				<span class="name-field" class:bad={problem !== null}>
					<input
						bind:this={customInput}
						value={custom}
						oninput={(event) => typed(event.currentTarget.value)}
						type="text"
						spellcheck="false"
						autocomplete="off"
						aria-labelledby="poster-name-label"
						aria-invalid={problem !== null}
						aria-describedby={problem ? 'poster-name-why' : undefined}
						data-testid="poster-name-pattern"
					/>
					<span class="ext" aria-hidden="true">{POSTER_EXTENSION}</span>
				</span>
				<Button
					disabled={custom.includes(POSTER_TOKEN)}
					onclick={insert}
					data-testid="poster-name-insert">Insert {POSTER_TOKEN}</Button
				>
				{#if problem}
					<span class="why" id="poster-name-why" data-testid="poster-name-why">{problem}</span>
				{/if}
			</div>
		{/if}
		{#if example}
			<p class="st-note name-line" data-testid="poster-name-example">
				Example: <span class="st-mono example">{example}</span>
			</p>
		{/if}
		<p class="st-note name-line">Changing it renames no file in the library.</p>
	</div>
	<span></span>
</div>

<style>
	.seg {
		display: inline-flex;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		overflow: hidden;
	}
	.seg label {
		position: relative;
		display: inline-flex;
		align-items: center;
		min-height: 32px;
		padding: 0 16px;
		color: var(--muted);
		font-size: 13px;
		cursor: pointer;
	}
	.seg label + label {
		border-left: 1px solid var(--line2);
	}
	.seg label:hover {
		color: var(--text);
	}
	.seg label.on {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.seg input {
		position: absolute;
		opacity: 0;
		inset: 0;
		margin: 0;
		cursor: pointer;
	}
	.seg label:has(input:focus-visible) {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
	.pattern {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 10px;
		margin-top: 10px;
	}
	/* The field and the extension Marquee adds read as one name. */
	.name-field {
		display: inline-flex;
		align-items: center;
		width: min(100%, 380px);
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		background: var(--panel2);
	}
	.name-field:focus-within {
		outline: 2px solid var(--gold);
		outline-offset: -1px;
	}
	.name-field.bad {
		border-color: var(--bad);
	}
	.name-field input {
		flex: 1;
		min-width: 0;
		height: 32px;
		padding: 0 4px 0 10px;
		border: 0;
		background: none;
		color: var(--text);
		font-family: var(--font-mono);
		font-size: 12.5px;
		outline: none;
	}
	.ext {
		padding: 0 10px 0 0;
		color: var(--faint);
		font-family: var(--font-mono);
		font-size: 12.5px;
	}
	.why {
		color: var(--bad);
		font-size: 12px;
	}
	.name-line {
		margin: 8px 0 0;
	}
	.name-line + .name-line {
		margin-top: 2px;
	}
	.example {
		color: var(--muted);
		overflow-wrap: anywhere;
	}
</style>
