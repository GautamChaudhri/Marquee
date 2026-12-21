<script lang="ts">
	/** The General tab's Interface card: the theme, and the formats every date and time on
	 *  the pages is written in. Its values join the tab's Save and apply on the page at once
	 *  when saved. */
	import type { AppSettings } from '#lib/api/types.ts';
	import Segmented from '#lib/ui/Segmented.svelte';
	import {
		dateOptions,
		THEME_LINES,
		THEME_OPTIONS,
		TIME_OPTIONS,
		timeExample
	} from './interface.ts';
	import './settings-rows.css';

	let { form = $bindable() }: { form: AppSettings } = $props();

	const today = new Date();
	const dates = dateOptions(today);
</script>

<section class="st-card" aria-labelledby="interface" data-testid="interface-card">
	<div class="st-head"><h2 id="interface">Interface</h2></div>
	<div class="st-row">
		<span class="st-label" id="theme-label">Theme</span>
		<div class="st-value">
			<Segmented
				name="theme"
				options={THEME_OPTIONS}
				bind:value={form.theme}
				labelledby="theme-label"
				testid="theme"
			/>
			<p class="st-note line" data-testid="theme-line">{THEME_LINES[form.theme]}</p>
		</div>
		<span></span>
	</div>
	<div class="st-row">
		<span class="st-label" id="time-format-label">Time format</span>
		<div class="st-value">
			<Segmented
				name="time-format"
				options={TIME_OPTIONS}
				bind:value={form.time_format}
				labelledby="time-format-label"
				testid="time-format"
			/>
			<p class="st-note line" data-testid="time-format-line">
				{timeExample(form.time_format, today)}
			</p>
		</div>
		<span></span>
	</div>
	<div class="st-row">
		<span class="st-label" id="date-format-label">Date format</span>
		<div class="st-value">
			<Segmented
				name="date-format"
				options={dates}
				bind:value={form.date_format}
				labelledby="date-format-label"
				testid="date-format"
			/>
		</div>
		<span></span>
	</div>
</section>

<style>
	.line {
		margin: 8px 0 0;
	}
</style>
