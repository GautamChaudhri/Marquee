<script lang="ts">
	import type { JobState } from '#lib/api/types.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import { STATE_WORDS } from './jobs';

	/** A job's state, in the word and the colour every page gives it. */
	let { state }: { state: JobState } = $props();

	const TONES = {
		queued: 'queue',
		running: 'info',
		succeeded: 'good',
		failed: 'bad',
		cancelled: 'neutral'
	} as const;
</script>

<Badge tone={TONES[state]}>{STATE_WORDS[state]}</Badge>
