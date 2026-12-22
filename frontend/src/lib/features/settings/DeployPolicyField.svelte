<script lang="ts">
	/** The "Deploy policy" row: Off, Missing, or All, with a line on what the choice does.
	 *  The Automation tab and the setup page's Posters step both use it; each saves `value`
	 *  its own way and asks before saving "All". */
	import type { AppSettings } from '#lib/api/types.ts';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import { POLICIES, POLICY_LABELS, POLICY_LINES } from './settings.ts';

	let { value = $bindable() }: { value: AppSettings['deploy_policy'] } = $props();

	const options = POLICIES.map((policy) => ({ value: policy, label: POLICY_LABELS[policy] }));
</script>

{#snippet line()}
	<span class:bad={value === 'all'}>{POLICY_LINES[value]}</span>
{/snippet}

<Row label="Deploy policy" labelId="policy-label" note={line} noteTestid="policy-line">
	<Segmented name="deploy-policy" {options} bind:value labelledby="policy-label" testid="policy" />
</Row>

<style>
	.bad {
		color: var(--bad);
	}
</style>
