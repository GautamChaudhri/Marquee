<script lang="ts">
	/** On every page while developer mode is on, except the General tab, whose card says
	 *  the same. Not dismissible: it stays as long as the mode does. */
</script>

<div class="banner" role="status" data-testid="developer-banner">
	<span class="mark" aria-hidden="true"></span>
	<span>Developer mode: authentication is off.</span>
	<a href="/settings?tab=general">Open general</a>
</div>

<style>
	.banner {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 6px 12px;
		margin: 0 0 14px;
		padding: 9px 14px;
		border: 1px solid var(--bad);
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--bad) 12%, var(--panel));
		color: var(--text);
		font-size: 13px;
		font-weight: 550;
	}
	.mark {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--bad);
		flex: none;
	}
	a {
		margin-left: auto;
		color: var(--text);
		font-weight: 500;
	}
</style>
