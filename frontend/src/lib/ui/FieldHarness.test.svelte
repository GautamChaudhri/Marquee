<script lang="ts">
	/** For fields.svelte.test.ts: the fields inside a Field and a Row, bound to values the test
	 *  can read. */
	import Field from './Field.svelte';
	import Row from './Row.svelte';
	import SearchField from './SearchField.svelte';
	import Select from './Select.svelte';
	import TextField from './TextField.svelte';

	let {
		error = null,
		note = null,
		onsort
	}: { error?: string | null; note?: string | null; onsort?: (value: string) => void } = $props();
	let title = $state('Alien');
	let limit = $state<number | null>(300);
	let sort = $state('title');
	let search = $state('');
</script>

<Field label="Title" {note} {error}><TextField bind:value={title} /></Field>
<Field label="Limit"><TextField type="number" bind:value={limit} /></Field>
<Field label="Sort" for="sort">
	<Select
		bind:value={sort}
		onchange={onsort}
		options={[
			{ value: 'title', label: 'Title' },
			{ value: 'year', label: 'Year' }
		]}
	/>
</Field>
<Field label="Own control">
	{#snippet children({ id })}<textarea {id}></textarea>{/snippet}
</Field>
<Row label="Port" for="port" {note} {error}><TextField type="number" value={80} /></Row>
<SearchField label="Search titles" bind:value={search} />
<output data-testid="values">{JSON.stringify({ title, limit, sort, search })}</output>
