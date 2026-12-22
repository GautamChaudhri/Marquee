<script lang="ts">
	/** The "Poster file name" row: the three choices, a pattern field for Custom, and an
	 *  example. The Automation tab and the setup page's Posters step both use it; each saves
	 *  `pattern` its own way. `reset()` shows a pattern from the server again (after a load,
	 *  a save, or a revert), choosing the matching preset. */
	import { tick, untrack } from 'svelte';
	import Button from '#lib/ui/Button.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import TextField from '#lib/ui/TextField.svelte';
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

	const choices = POSTER_NAME_CHOICES.map(({ mode, label }) => ({ value: mode, label }));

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

{#snippet facts()}
	{#if example}
		<span class="line" data-testid="poster-name-example">Example: <code>{example}</code></span>
	{/if}
	<span class="line">Existing files: Not renamed</span>
{/snippet}

<Row
	label="Poster file name"
	labelId="poster-name-label"
	note={facts}
	error={mode === 'custom' ? problem : null}
	errorTestid="poster-name-why"
	testid="poster-name-row"
>
	<Segmented
		name="poster-name"
		options={choices}
		value={mode}
		onchange={choose}
		labelledby="poster-name-label"
		testid="poster-name"
	/>
	{#if mode === 'custom'}
		<div class="pattern">
			<!-- The field and the extension Marquee adds read as one name. -->
			<span class="name">
				<TextField
					mono
					bind:element={customInput}
					value={custom}
					oninput={(event) => typed(event.currentTarget.value)}
					spellcheck="false"
					autocomplete="off"
					data-testid="poster-name-pattern"
				/>
				<code aria-hidden="true">{POSTER_EXTENSION}</code>
			</span>
			<Button
				disabled={custom.includes(POSTER_TOKEN)}
				onclick={insert}
				data-testid="poster-name-insert">Insert {POSTER_TOKEN}</Button
			>
		</div>
	{/if}
</Row>

<style>
	.pattern {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-8);
		margin-top: var(--space-8);
	}
	.name {
		display: inline-flex;
		align-items: center;
		gap: var(--space-6);
		width: min(100%, 420px);
		color: var(--muted);
	}
	.name code {
		flex: none;
		white-space: nowrap;
	}
	.line {
		display: block;
	}
	.line + .line {
		margin-top: var(--space-2);
	}
</style>
