<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';
	import './controls.css';
	import { useField } from './field-context.ts';

	/** A text field: words, a password, an address, or a number. Inside a Field or a Row it
	 *  takes its id, description, and invalid look from there. `mono` is for paths and patterns;
	 *  `lg` for the sign-in and account forms; `width` narrows it (it fills its place
	 *  otherwise). */
	let {
		value = $bindable(),
		type = 'text',
		size = 'md',
		mono = false,
		invalid = undefined,
		width = undefined,
		id = undefined,
		element = $bindable(),
		...rest
	}: Omit<HTMLInputAttributes, 'size' | 'type' | 'value' | 'class'> & {
		/** A number field gives a number, or null while it is empty. */
		value?: string | number | null;
		type?: 'text' | 'password' | 'url' | 'number';
		size?: 'sm' | 'md' | 'lg';
		mono?: boolean;
		invalid?: boolean;
		width?: string;
		/** The input itself, for a caller that moves its cursor. */
		element?: HTMLInputElement | null;
	} = $props();

	const field = useField();
	const refused = $derived(invalid ?? field?.invalid ?? false);
</script>

<input
	aria-describedby={field?.describedby}
	{...rest}
	{...{ type }}
	bind:this={element}
	bind:value
	id={id ?? field?.id}
	class={['control', 'text', size, { mono }]}
	style:width
	aria-invalid={refused || undefined}
/>

<style>
	.text {
		width: 100%;
	}
	.sm {
		min-height: var(--control-h-sm);
	}
	.lg {
		min-height: var(--control-h-lg);
		padding: 0 var(--space-12);
		font-size: var(--fs-body);
	}
	.mono {
		font-family: var(--font-mono);
		font-size: var(--fs-note);
	}
</style>
