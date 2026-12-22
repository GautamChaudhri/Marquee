<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLAnchorAttributes, HTMLButtonAttributes } from 'svelte/elements';
	import Icon from './Icon.svelte';

	type Common = Omit<HTMLButtonAttributes, 'children' | 'class' | 'aria-label'> &
		Pick<HTMLAnchorAttributes, 'target' | 'rel' | 'download'> & {
			/** `primary`: the one gold action of a view. `good`: the act that chooses (green).
			 *  `danger`: removes or refuses. `link`: a quiet action with no fill or border.
			 *  `dashed`: makes a new item. */
			variant?: 'primary' | 'secondary' | 'danger' | 'good' | 'link' | 'dashed';
			/** `sm` for the other actions in a table row, a card's or a tile's foot, a notice, a
			 *  toast, and a popup's filter row; Save, Cancel, and Revert are `md` anywhere. `lg` on
			 *  the sign-in and account forms. */
			size?: 'sm' | 'md' | 'lg';
			/** Working: a turning mark, and no second press. */
			busy?: boolean;
			/** Draws a link that looks the same. */
			href?: string;
			/** Makes it a toggle: `aria-pressed`, with the switched-on look while true. */
			pressed?: boolean;
			/** Takes the full width of its container. */
			wide?: boolean;
		};
	type Worded = { children: Snippet; icon?: undefined; look?: undefined; 'aria-label'?: string };
	/** An icon alone, in a circle: it needs a name of its own. */
	type IconOnly = {
		/** A name from Icon.svelte. */
		icon: string;
		'aria-label': string;
		/** `bare`: no fill or border until the pointer is on it. `overlay`: over a picture. */
		look?: 'bare' | 'overlay';
		children?: undefined;
	};

	let {
		variant = 'secondary',
		size = 'md',
		busy = false,
		disabled = false,
		type = 'button',
		href,
		pressed,
		wide = false,
		icon,
		look,
		children,
		...rest
	}: Common & (Worded | IconOnly) = $props();

	const off = $derived(disabled || busy);
	const toggled = $derived(pressed ?? rest['aria-pressed']);
	const iconSize = $derived(size === 'sm' ? 14 : size === 'lg' ? 18 : 16);
	const classes = $derived(['btn', variant, size, look, { round: icon !== undefined, wide }]);
</script>

{#snippet content()}
	{#if busy}<span class="spin" aria-hidden="true"><Icon name="refresh" size={14} /></span>{/if}
	{#if icon === undefined}{@render children?.()}{:else if !busy}<Icon
			name={icon}
			size={iconSize}
		/>{/if}
{/snippet}

{#if href !== undefined}
	<!-- A link that must not be followed has no address, does nothing, and says so. -->
	<a
		{...rest as HTMLAnchorAttributes}
		href={off ? undefined : href}
		onclick={off ? undefined : (rest.onclick as unknown as HTMLAnchorAttributes['onclick'])}
		role={off ? 'link' : undefined}
		class={classes}
		aria-disabled={off || undefined}
		aria-busy={busy || undefined}>{@render content()}</a
	>
{:else}
	<button
		{...rest}
		{type}
		class={classes}
		disabled={off}
		aria-pressed={toggled}
		aria-busy={busy || undefined}>{@render content()}</button
	>
{/if}

<style>
	/* Each variant names its colours, at rest and under the pointer; one rule draws them. A
	   disabled button has no hover, and a hover never costs a button its own edge. */
	.btn {
		--edge: var(--line2);
		--fill: var(--panel2);
		--ink-on: var(--text);
		--edge-hover: var(--faint);
		--fill-hover: var(--fill);
		--ink-hover: var(--ink-on);
		--lift: none;

		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-6);
		min-height: var(--control-h);
		padding: 0 14px;
		border: 1px solid var(--edge);
		border-radius: var(--radius-pill);
		background: var(--fill);
		color: var(--ink-on);
		font: inherit;
		font-size: var(--fs-control);
		font-weight: 500;
		line-height: 1.3;
		white-space: nowrap;
		text-decoration: none;
		cursor: pointer;
	}
	.btn:hover:not(:disabled, [aria-disabled='true']) {
		border-color: var(--edge-hover);
		background: var(--fill-hover);
		color: var(--ink-hover);
		filter: var(--lift);
	}
	.btn:disabled,
	.btn[aria-disabled='true'] {
		opacity: var(--disabled-opacity);
		cursor: not-allowed;
	}

	.sm {
		min-height: var(--control-h-sm);
		padding: 0 11px;
	}
	.lg {
		min-height: var(--control-h-lg);
		padding: 0 var(--space-20);
		font-size: var(--fs-body);
	}
	.wide {
		width: 100%;
	}

	.primary {
		--edge: var(--gold-deep);
		--edge-hover: var(--gold-deep);
		--fill: var(--gold-fill);
		--ink-on: var(--on-gold);
		--lift: brightness(1.07);
		font-weight: 600;
	}
	.good {
		--edge: color-mix(in srgb, var(--good) 70%, var(--ink));
		--edge-hover: var(--edge);
		--fill: var(--good);
		--ink-on: var(--on-good);
		--lift: brightness(1.07);
		font-weight: 600;
	}
	.danger {
		--edge: color-mix(in srgb, var(--bad) var(--tone-border), transparent);
		--edge-hover: color-mix(in srgb, var(--bad) var(--tone-border-hover), transparent);
		--fill: color-mix(in srgb, var(--bad) var(--tone-fill), var(--panel));
		--fill-hover: color-mix(in srgb, var(--bad) var(--tone-fill-hover), var(--panel));
		--ink-on: var(--bad);
	}
	.link {
		--edge: transparent;
		--edge-hover: transparent;
		--fill: transparent;
		--fill-hover: var(--panel2);
		--ink-on: var(--gold-copy);
		padding: 0 10px;
	}
	.dashed {
		--fill: transparent;
		--ink-on: var(--muted);
		--ink-hover: var(--text);
		border-style: dashed;
	}

	/* An icon alone: a circle as tall as the button beside it. */
	.round {
		flex: none;
		width: var(--control-h);
		padding: 0;
	}
	.round.sm {
		width: var(--control-h-sm);
	}
	.round.lg {
		width: var(--control-h-lg);
	}
	.round.secondary {
		--ink-on: var(--muted);
		--ink-hover: var(--text);
	}
	.round.bare {
		--edge: transparent;
		--edge-hover: transparent;
		--fill: transparent;
		--fill-hover: var(--panel2);
	}
	/* Over a picture: near enough to solid that the icon reads on any artwork. */
	.round.overlay {
		--fill: color-mix(in srgb, var(--panel) 88%, transparent);
		--ink-on: var(--text);
	}

	.btn[aria-pressed='true'] {
		--edge: var(--switched-border);
		--edge-hover: var(--switched-border);
		--fill: var(--switched-bg);
		--fill-hover: var(--switched-bg);
		--ink-on: var(--switched-text);
		--ink-hover: var(--switched-text);
	}

	.spin {
		display: inline-grid;
		animation: mq-spin 1s linear infinite;
	}
</style>
