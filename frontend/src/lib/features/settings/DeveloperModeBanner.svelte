<script lang="ts">
	/** On every page while developer mode is on, except the General tab, whose card says
	 *  the same. Not dismissible: it stays as long as the mode does. */
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
</script>

<div class="banner" role="status" data-testid="developer-banner">
	<StatusDot tone="bad" inline quiet label="Developer mode" />
	<span>Developer mode: On · Authentication: Off</span>
	<span class="end"><TextLink href="/settings?tab=general">General settings</TextLink></span>
</div>

<style>
	.banner {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-6) var(--space-12);
		margin: 0 0 14px;
		padding: var(--space-8) 14px;
		border: 1px solid color-mix(in srgb, var(--bad) var(--tone-border), transparent);
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--bad) var(--tone-fill), var(--panel));
		color: var(--text);
		font-size: var(--fs-control);
		font-weight: 600;
	}
	.end {
		margin-left: auto;
		font-weight: 500;
	}
</style>
