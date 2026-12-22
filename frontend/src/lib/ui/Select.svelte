<script lang="ts" generics="T extends string | number">
	import type { Snippet } from 'svelte';
	import type { HTMLSelectAttributes } from 'svelte/elements';
	import './controls.css';
	import { useControl } from './field-context.svelte.ts';
	import Icon from './Icon.svelte';

	/** A choice from a list, with one drawn arrow. `options` lists the choices; `children` takes
	 *  `<option>` elements instead, where they need groups. Inside a Field or a Row it takes its
	 *  id, description, and invalid look from there. */
	let {
		value = $bindable(),
		options = [],
		size = 'md',
		invalid = undefined,
		width = undefined,
		id = undefined,
		onchange = undefined,
		children,
		...rest
	}: Omit<HTMLSelectAttributes, 'size' | 'value' | 'class' | 'onchange' | 'children'> & {
		value?: T;
		options?: readonly { value: T; label: string; disabled?: boolean }[];
		size?: 'sm' | 'md' | 'lg';
		invalid?: boolean;
		width?: string;
		/** Called with the new choice. */
		onchange?: (value: T) => void;
		children?: Snippet;
	} = $props();

	const control = useControl(() => ({ ...rest, id, invalid }));
	// A select without a value takes its first option by itself, which is no choice of
	// anyone's: `onchange` tells of the browser's own change event only.
	let taken = $state.raw<T>();
	function take(next: T) {
		taken = next;
		value = next;
	}
</script>

<span class="select" class:off={rest.disabled} style:width>
	<select
		{...rest}
		{...control.attributes}
		bind:value={() => value, (next) => take(next as T)}
		onchange={() => onchange?.(taken as T)}
		class={['control', 'choice', size]}
	>
		{#if children}{@render children()}{:else}
			{#each options as option (option.value)}
				<option value={option.value} disabled={option.disabled}>{option.label}</option>
			{/each}
		{/if}
	</select>
	<span class="arrow" aria-hidden="true"><Icon name="chevron-down" size={14} /></span>
</span>

<style>
	.select {
		position: relative;
		display: inline-grid;
		min-width: 0;
		max-width: 100%;
	}
	.choice {
		width: 100%;
		padding-right: 30px;
		appearance: none;
		text-overflow: ellipsis;
		cursor: pointer;
	}
	.sm {
		min-height: var(--control-h-sm);
	}
	.lg {
		min-height: var(--control-h-lg);
		padding-left: var(--space-12);
		font-size: var(--fs-body);
	}
	.arrow {
		position: absolute;
		top: 0;
		right: 10px;
		bottom: 0;
		display: grid;
		place-items: center;
		color: var(--muted);
		pointer-events: none;
	}
	.off .arrow {
		opacity: var(--disabled-opacity);
	}
</style>
