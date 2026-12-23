<script lang="ts">
	import type { Deployment } from '#lib/api/types.ts';
	import { deploymentSummary, restoreTarget } from '#lib/features/runs/runs.ts';
	import UnrankedBadge from '#lib/features/runs/UnrankedBadge.svelte';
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
					{:else if deployment.previous_sha256}
						<span>—</span>
					{/if}
				</div>
				<div class="what">
					<span
						class="summary"
						title={deployment.source_file ? `File: ${deployment.source_file}` : undefined}
						>{deploymentSummary(deployment)}
						{#if deployment.run_type === 'unranked'}<UnrankedBadge />{/if}</span
					>
					<span class="meta">
						Deployment {deployment.id} · {formatWhen(deployment.created_at)} · Previous: {restoreTarget(
							deployment
						)}
					</span>
				</div>
			</div>
			<Button
				size="sm"
				busy={busyId === deployment.id}
				disabled={disabled && busyId !== deployment.id}
				onclick={() => onRestore(deployment)}
			>
				Restore
			</Button>
		</li>
	{/each}
</ol>

<style>
	/* Rows of a card, a hairline between them. */
	.history {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-16);
		padding: var(--space-12) 0;
	}
	li + li {
		border-top: 1px solid var(--line);
	}
	.left {
		display: flex;
		align-items: center;
		gap: var(--space-12);
		min-width: 0;
	}
	.thumb {
		flex: none;
		width: 40px;
		height: 60px;
		border-radius: var(--radius-xs);
		overflow: hidden;
		border: 1px solid var(--line);
		background: var(--panel2);
		display: grid;
		place-items: center;
		color: var(--faint);
		font-size: var(--fs-note);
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
		gap: var(--space-2);
		min-width: 0;
	}
	.summary {
		font-size: var(--fs-control);
		overflow-wrap: anywhere;
	}
	.meta {
		font-size: var(--fs-note);
		color: var(--muted);
	}
</style>
