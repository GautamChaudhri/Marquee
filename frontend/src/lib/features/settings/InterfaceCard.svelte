<script lang="ts">
	/** The General tab's Interface card: the theme, and the formats every date and time on
	 *  the pages is written in. Its values join the tab's Save and apply on the page at once
	 *  when saved. */
	import type { AppSettings } from '#lib/api/types.ts';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import { dateOptions, themeLine, THEME_OPTIONS, TIME_OPTIONS, timeExample } from './interface.ts';

	let { form = $bindable() }: { form: AppSettings } = $props();

	const today = new Date();
	const dates = dateOptions(today);
</script>

<Card labelledby="interface" testid="interface-card">
	<CardHead title="Interface" id="interface" />
	<Row label="Theme" labelId="theme-label" note={themeLine(form.theme)} noteTestid="theme-line">
		<Segmented
			name="theme"
			options={THEME_OPTIONS}
			bind:value={form.theme}
			labelledby="theme-label"
			testid="theme"
		/>
	</Row>
	<Row
		label="Time format"
		labelId="time-format-label"
		note={timeExample(form.time_format, today)}
		noteTestid="time-format-line"
	>
		<Segmented
			name="time-format"
			options={TIME_OPTIONS}
			bind:value={form.time_format}
			labelledby="time-format-label"
			testid="time-format"
		/>
	</Row>
	<Row label="Date format" labelId="date-format-label">
		<Segmented
			name="date-format"
			options={dates}
			bind:value={form.date_format}
			labelledby="date-format-label"
			testid="date-format"
		/>
	</Row>
</Card>
