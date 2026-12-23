<script lang="ts" module>
	export interface NavItem {
		href: string;
		label: string;
		icon: string;
		/** Whether the item is the current page's section. */
		active: boolean;
		/** A number to show beside the label, such as how many reviews wait; none when null. */
		count?: number | null;
		/** A small bad-coloured dot beside the label, saying something there needs attention;
		 *  the text is its tooltip and what a screen reader hears. None when null. */
		alert?: string | null;
	}
</script>

<script lang="ts">
	import CountDot from './CountDot.svelte';
	import Icon from './Icon.svelte';
	import StatusDot from './StatusDot.svelte';

	let { items }: { items: NavItem[] } = $props();
</script>

<nav aria-label="Main">
	<a class="brand" href="/">Marquee</a>
	<ul>
		{#each items as item (item.href)}
			<li>
				<a
					href={item.href}
					class:on={item.active}
					aria-current={item.active ? 'page' : undefined}
					title={item.label}
				>
					<Icon name={item.icon} size={17} />
					<span class="label">{item.label}</span>
					{#if item.alert}<span class="alert"
							><StatusDot inline tone="bad" label={item.alert} testid="nav-alert" /></span
						>{/if}
					{#if item.count}<span class="count"
							><CountDot inline tooltip={false} count={item.count} label="Awaiting review" /></span
						>{/if}
				</a>
			</li>
		{/each}
	</ul>
</nav>

<style>
	nav {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: var(--space-16) var(--space-12);
	}
	.brand {
		font-weight: 700;
		font-size: var(--fs-popup);
		letter-spacing: -0.01em;
		color: var(--gold-copy);
		padding: 0 var(--space-12);
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}
	ul a {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: var(--space-8) var(--space-12);
		border-radius: var(--radius-pill);
		color: var(--muted);
	}
	ul a:hover {
		color: var(--text);
		background: var(--panel2);
	}
	ul a.on {
		color: var(--text);
		background: var(--switched-bg);
	}
	.alert {
		margin-left: auto;
		display: inline-flex;
	}
	.count {
		margin-left: auto;
		display: inline-flex;
	}
	@media (max-width: 720px) {
		nav {
			flex-direction: row;
			align-items: center;
			gap: var(--space-12);
			padding: var(--space-8) var(--space-12);
		}
		ul {
			flex-direction: row;
			gap: var(--space-2);
		}
		ul a {
			/* One height with a count and without: the dot is taller than an icon. */
			min-height: var(--control-h);
			padding: var(--space-6) var(--space-8);
			gap: var(--space-4);
		}
		/* Icons only on a narrow screen; the label stays for screen readers. */
		.label {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
		/* Beside the icon on a narrow screen, where the label is hidden. */
		.alert {
			margin-left: -2px;
			align-self: flex-start;
		}
	}
</style>
