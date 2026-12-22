<script lang="ts">
	/** For choices.svelte.test.ts: switches in rows, alone, beside another control, and named by
	 *  words elsewhere. */
	import Row from './Row.svelte';
	import Switch from './Switch.svelte';
	import TextField from './TextField.svelte';

	let { onchange }: { onchange?: (checked: boolean) => void } = $props();
	let on = $state(false);
</script>

<Row label="Run new movies" note="Applies to: Movies added by a sync">
	{#snippet end()}<Switch bind:checked={on} label={on ? 'On' : 'Off'} {onchange} />{/snippet}
</Row>
<Row label="Two switches">
	<Switch label="Off" />
	<Switch label="Second" />
</Row>
<Row label="Port">
	<TextField value="80" />
	{#snippet end()}<Switch label="Use default" />{/snippet}
</Row>
<h3 id="source">fanart.tv</h3>
<span id="used">Used in runs</span>
<Switch label="On" labelledby="source used" />
