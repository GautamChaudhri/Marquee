<script lang="ts" generics="T extends string | number">
	import type { Snippet } from 'svelte';
	import type { HTMLSelectAttributes } from 'svelte/elements';
	import './controls.css';
	import { useField } from './field-context.ts';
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

	const field = useField();
	function choose(next: T) {
		// A select without a value yet takes its first option: that is no choice of anyone's.
		const chosen = value !== undefined;
		value = next;
		if (chosen) onchange?.(next);
	}
	const refused = $derived(invalid ?? field?.invalid ?? false);
</script>

<span class="select" class:off={rest.disabled} style:width>
	<select
		aria-describedby={field?.describedby}
		{...rest}
		bind:value={() => value, (next) => choose(next as T)}
		id={id ?? field?.id}
		class={['control', 'choice', size]}
		aria-invalid={refused || undefined}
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
