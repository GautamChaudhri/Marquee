<script lang="ts">
	/** For fields.svelte.test.ts: labels with two controls, with none of their own id, and with
	 *  callers that bring attributes of their own. */
	import Field from './Field.svelte';
	import Row from './Row.svelte';
	import Select from './Select.svelte';
	import TextField from './TextField.svelte';

	let { swapped = false }: { swapped?: boolean } = $props();
	const options = [{ value: 'a', label: 'A' }];
</script>

<Field label="Two in a field">
	<TextField value="" />
	<Select {options} aria-label="Sort, field" />
</Field>
<Row label="Two in a row">
	<TextField value="" />
	<Select {options} aria-label="Sort, row" />
</Row>
<Row label="Row label"><TextField value="" /></Row>
<Row label="Not this"><TextField value="" aria-label="Own name" /></Row>
<Row label="Own id"><TextField value="" id="mine" /></Row>
<Field label="Swapped">
	{#if swapped}<Select {options} />{:else}<TextField value="" />{/if}
</Field>
<Field label="Described textbox" note="Unit: seconds">
	<TextField value="" aria-describedby="more" aria-invalid="true" />
</Field>
<Field label="Described combobox" note="Unit: seconds">
	<Select {options} aria-describedby="more" aria-invalid={true} />
</Field>
<p id="more">Up to 600</p>
