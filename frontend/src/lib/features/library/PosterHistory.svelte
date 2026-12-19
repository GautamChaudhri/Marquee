<script lang="ts">
	import type { Deployment } from '#lib/api/types.ts';
	import { deploymentSummary, restoreTarget } from '#lib/features/runs/runs.ts';
	import { formatWhen } from '#lib/format.ts';
	import Button from '#lib/ui/Button.svelte';

	/** A movie's deployments, newest first, each with a preview of the backed-up poster and
	 *  the button that restores what was there before it. */
	let {
		deployments,
		busyId = null,
		disabled = false,
		onRestore
	}: {
		deployments: Deployment[];
		busyId?: number | null;
		disabled?: boolean;
		onRestore: (deployment: Deployment) => void;
	} = $props();

	let brokenIds = $state<Record<number, boolean>>({});
</script>

<ol class="history" data-testid="poster-history">
	{#each deployments as deployment (deployment.id)}
		<li>
			<div class="left">
				<div class="thumb" aria-hidden="true">
					{#if deployment.backup_image_url && !brokenIds[deployment.id]}
						<img
							src="{deployment.backup_image_url}?width=160"
							alt=""
							width="40"
							height="60"
							loading="lazy"
							decoding="async"
							onerror={() => (brokenIds[deployment.id] = true)}
						/>
					{:else}
						<span>{deployment.previous_sha256 ? '—' : 'None'}</span>
					{/if}
				</div>
				<div class="what">
					<span class="summary" title={deployment.source_file ?? undefined}
						>{deploymentSummary(deployment)}</span
					>
					<span class="meta">
						Deployment {deployment.id} · {formatWhen(deployment.created_at)} · Previous: {restoreTarget(
							deployment
						)}
					</span>
				</div>
			</div>
			<Button
				variant="secondary"
				busy={busyId === deployment.id}
				disabled={disabled && busyId !== deployment.id}
				onclick={() => onRestore(deployment)}
			>
				Restore previous
			</Button>
		</li>
	{/each}
</ol>

<style>
	.history {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 8px 14px;
		padding: 10px 12px;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--panel);
	}
	.left {
		display: flex;
		align-items: center;
		gap: 12px;
		min-width: 0;
	}
	.thumb {
		flex: none;
		width: 40px;
		height: 60px;
		border-radius: 4px;
		overflow: hidden;
		border: 1px solid var(--line);
		background: var(--panel2);
		display: grid;
		place-items: center;
		color: var(--faint);
		font-size: 10px;
	}
	.thumb img {
		width: 100%;
		height: 100%;
		object-fit: cover;
		display: block;
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.summary {
		font-size: 13px;
		overflow-wrap: anywhere;
	}
	.meta {
		font-size: 12px;
		color: var(--muted);
	}
</style>
