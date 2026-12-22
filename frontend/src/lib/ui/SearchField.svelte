<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';
	import Icon from './Icon.svelte';

	/** A search field: a pill with a magnifier. `label` names it for a screen reader, and is
	 *  its placeholder too unless `placeholder` says otherwise. `width` narrows it. */
	let {
		value = $bindable(''),
		label,
		placeholder = undefined,
		size = 'md',
		width = undefined,
		element = $bindable(),
		...rest
	}: Omit<
		HTMLInputAttributes,
		'size' | 'type' | 'value' | 'class' | 'aria-label' | 'placeholder'
	> & {
		value?: string;
		label: string;
		placeholder?: string;
		size?: 'sm' | 'md';
		width?: string;
		element?: HTMLInputElement | null;
	} = $props();
</script>

<span class="search {size}" class:off={rest.disabled} style:width>
	<span class="glass" aria-hidden="true"><Icon name="search" size={14} /></span>
	<input
		{...rest}
		bind:this={element}
		bind:value
		type="search"
		aria-label={label}
		placeholder={placeholder ?? label}
	/>
</span>

<style>
	.search {
		position: relative;
		display: inline-grid;
		width: 100%;
		min-width: 0;
		max-width: 100%;
	}
	.glass {
		position: absolute;
		top: 0;
		bottom: 0;
		left: 13px;
		display: grid;
		place-items: center;
		color: var(--faint);
		pointer-events: none;
	}
	input {
		width: 100%;
		min-width: 0;
		min-height: var(--control-h);
		padding: 0 13px 0 34px;
		border: 1px solid var(--line2);
		border-radius: var(--radius-pill);
		background: var(--field-bg);
		color: var(--text);
		font: inherit;
		font-size: var(--fs-control);
		appearance: none;
	}
	.sm input {
		min-height: var(--control-h-sm);
	}
	input::placeholder {
		color: var(--faint);
		opacity: 1;
	}
	input:hover:not(:disabled) {
		border-color: var(--faint);
	}
	.off {
		opacity: var(--disabled-opacity);
	}
	input:disabled {
		cursor: not-allowed;
	}
</style>
