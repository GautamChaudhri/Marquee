<script lang="ts">
	/** Mediux on the Connections tab. It needs no key: its card is the switch that lets runs
	 *  ask it for posters, and the last check of its service (its configuration route, asked
	 *  by the worker every 15 minutes while the switch is on, or by Test here). */
	import type { PosterSources } from '#lib/api/types.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import { sourceStatusView } from './settings.ts';

	let {
		sources,
		checking = false,
		saving = false,
		onCheck,
		onSwitch
	}: {
		sources: PosterSources;
		checking?: boolean;
		saving?: boolean;
		onCheck: () => void;
		onSwitch: (on: boolean) => void;
	} = $props();

	const view = $derived(sourceStatusView(checking ? 'checking' : sources.mediux.status));
</script>

<section class="card" aria-labelledby="conn-mediux-name" data-testid="connection-mediux">
	<header>
		<h2 id="conn-mediux-name">Mediux</h2>
		<span class="status {view.tone}" data-testid="mediux-status">
			<StatusDot inline quiet tone={view.tone} label={view.label} />
			{view.label}
		</span>
		<div class="buttons">
			<Button busy={checking} onclick={onCheck} data-testid="mediux-check">Test</Button>
		</div>
	</header>
	{#if sources.mediux.detail && !checking}
		<div class="detail" data-testid="mediux-detail">
			<Notice tone={view.tone === 'bad' ? 'bad' : 'info'} message={sources.mediux.detail} />
		</div>
	{/if}
	<dl>
		<dt>Used in runs</dt>
		<dd>
			<Switch
				checked={sources.mediux_enabled}
				label={sources.mediux_enabled ? 'On' : 'Off'}
				disabled={saving}
				onchange={onSwitch}
				testid="mediux-switch"
			/>
		</dd>
		<dt>Key</dt>
		<dd>None needed</dd>
		<dt>Checked</dt>
		<dd>{sources.mediux.checked_at ? formatWhen(sources.mediux.checked_at) : 'Never'}</dd>
	</dl>
	<p class="note">Each Mediux poster is shown with its creator's name.</p>
</section>

<style>
	.card {
		background: var(--panel);
		border: 1px solid var(--line);
		border-radius: var(--radius);
		padding: 16px 18px 18px;
	}
	header {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 14px;
	}
	h2 {
		margin: 0;
		font-size: 15px;
		font-weight: 650;
	}
	.status {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		font-size: 13px;
		font-weight: 600;
	}
	.status.good {
		color: var(--good);
	}
	.status.bad {
		color: var(--bad);
	}
	.status.muted {
		color: var(--muted);
	}
	.buttons {
		margin-left: auto;
		display: flex;
		gap: 8px;
	}
	.detail {
		margin-top: 12px;
	}
	dl {
		display: grid;
		grid-template-columns: minmax(110px, 160px) minmax(0, 1fr);
		margin: 14px 0 0;
		font-size: 13px;
	}
	dt,
	dd {
		margin: 0;
		padding: 8px 0;
		border-top: 1px solid var(--line);
	}
	dt {
		display: flex;
		align-items: center;
		color: var(--muted);
	}
	.note {
		margin: 12px 0 0;
		color: var(--muted);
		font-size: 12.5px;
	}
</style>
