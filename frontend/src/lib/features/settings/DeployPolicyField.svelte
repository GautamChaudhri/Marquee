<script lang="ts">
	/** The "Deploy policy" row: Off, Missing, or All, with a line on what the choice does.
	 *  The Automation tab and the setup page's Posters step both use it; each saves `value`
	 *  its own way and asks before saving "All". */
	import type { AppSettings } from '#lib/api/types.ts';
	import { POLICIES, POLICY_LABELS, POLICY_LINES } from './settings.ts';

	let { value = $bindable() }: { value: AppSettings['deploy_policy'] } = $props();
</script>

<div class="st-row">
	<span class="st-label" id="policy-label">Deploy policy</span>
	<div class="st-value">
		<div class="seg" role="radiogroup" aria-labelledby="policy-label">
			{#each POLICIES as policy (policy)}
				<label class:on={value === policy}>
					<input
						type="radio"
						name="deploy-policy"
						value={policy}
						bind:group={value}
						data-testid="policy-{policy}"
					/>
					{POLICY_LABELS[policy]}
				</label>
			{/each}
		</div>
		<p class="st-note policy-line" class:bad={value === 'all'} data-testid="policy-line">
			{POLICY_LINES[value]}
		</p>
	</div>
	<span></span>
</div>

<style>
	.seg {
		display: inline-flex;
		border: 1px solid var(--line2);
		border-radius: var(--radius-sm);
		overflow: hidden;
	}
	.seg label {
		position: relative;
		display: inline-flex;
		align-items: center;
		min-height: 32px;
		padding: 0 16px;
		color: var(--muted);
		font-size: 13px;
		cursor: pointer;
	}
	.seg label + label {
		border-left: 1px solid var(--line2);
	}
	.seg label:hover {
		color: var(--text);
	}
	.seg label.on {
		background: var(--gold-soft);
		color: var(--gold-copy);
		font-weight: 600;
	}
	.seg input {
		position: absolute;
		opacity: 0;
		inset: 0;
		margin: 0;
		cursor: pointer;
	}
	.seg label:has(input:focus-visible) {
		outline: 2px solid var(--gold);
		outline-offset: -2px;
	}
	.policy-line {
		margin: 8px 0 0;
	}
</style>
