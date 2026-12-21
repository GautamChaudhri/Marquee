<script lang="ts">
	/** The Settings page's General tab: the account, the API key, developer mode, how the
	 *  pages look and write times, what this installation writes to its log, how long the GPU process lives,
	 *  and the outbound proxy. Edits wait for Save (one request with what changed); a saved
	 *  value applies without a restart. The account, key and developer mode cards act at once. */
	import { onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings, AppSettingsInfo } from '#lib/api/types.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import { developerMode } from '#lib/stores/access.ts';
	import { applyInterface, themeChoice } from '#lib/stores/theme.ts';
	import AccountCard from './AccountCard.svelte';
	import ApiKeyCard from './ApiKeyCard.svelte';
	import DeveloperModeCard from './DeveloperModeCard.svelte';
	import InterfaceCard from './InterfaceCard.svelte';
	import NetworkCard from './NetworkCard.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		changes,
		GENERAL_KEYS,
		idleLine,
		LOG_LEVEL_LINES,
		LOG_LEVELS,
		memoryLine,
		NUMBER_BOUNDS,
		passwordSent,
		validNumber,
		type ProxyPasswordForm
	} from './settings.ts';
	import './settings-rows.css';

	let { dirty = $bindable(false) }: { dirty?: boolean } = $props();

	let stored = $state<AppSettings | null>(null);
	let keyHint = $state('');
	let form = $state<AppSettings | null>(null);
	let error = $state<string | null>(null);
	let saving = $state(false);
	let password = $state<ProxyPasswordForm>({ typed: '', remove: false });
	let kept = $state({ set: false, hint: '' });
	let networkValid = $state(true);

	const update = $derived.by(() => {
		if (!stored || !form) return {};
		const found = changes(stored, form, GENERAL_KEYS);
		const sent = passwordSent(password);
		return sent === null ? found : { ...found, proxy_password: sent };
	});
	$effect(() => {
		dirty = Object.keys(update).length > 0;
	});
	// The top bar's theme button saves at once: follow a change it makes, unless the card's
	// theme is being edited.
	let seenChoice = get(themeChoice);
	$effect(() => {
		const choice = $themeChoice;
		if (choice === seenChoice) return;
		seenChoice = choice;
		untrack(() => {
			if (!stored || !form || stored.theme === choice) return;
			if (form.theme === stored.theme) form.theme = choice;
			stored = { ...stored, theme: choice };
		});
	});
	const idleValid = $derived(form ? validNumber('gpu_idle_seconds', form.gpu_idle_seconds) : true);
	const memoryValid = $derived(
		form ? validNumber('gpu_child_max_rss_mb', form.gpu_child_max_rss_mb) : true
	);

	function apply(info: AppSettingsInfo) {
		keyHint = info.api_key_hint;
		kept = { ...info.proxy_password };
		password = { typed: '', remove: false };
		stored = info.values;
		form = { ...info.values };
	}

	async function load() {
		error = null;
		const result = await call(api.GET('/api/settings'));
		if (result.ok) apply(result.data);
		else error = result.message;
	}

	async function save() {
		saving = true;
		const result = await call(api.PUT('/api/settings', { body: update }));
		saving = false;
		if (!result.ok) {
			toast(`Not saved: ${result.message}`, 'bad');
			return;
		}
		apply(result.data);
		applyInterface(result.data.values);
		toast('Saved', 'good');
	}

	function revert() {
		if (stored) form = { ...stored };
		password = { typed: '', remove: false };
	}

	onMount(() => {
		void load();
	});
</script>

{#if error}
	<Notice tone="bad" message="Failed to load: {error}">
		{#snippet action()}<Button onclick={load}>Try again</Button>{/snippet}
	</Notice>
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<div class="st-cards">
		<AccountCard />
		<ApiKeyCard hint={keyHint} hidden={$developerMode} />
		<DeveloperModeCard onsaved={(info) => (keyHint = info.api_key_hint)} />
		<InterfaceCard bind:form />

		<section class="st-card" aria-labelledby="logging" data-testid="logging-card">
			<div class="st-head"><h2 id="logging">Logging</h2></div>
			<div class="st-row">
				<span class="st-label" id="log-level-label">Log level</span>
				<div class="st-value">
					<Segmented
						name="log-level"
						options={LOG_LEVELS}
						bind:value={form.log_level}
						labelledby="log-level-label"
						testid="log-level"
					/>
					<p class="st-note line" data-testid="log-level-line">
						{LOG_LEVEL_LINES[form.log_level]}
					</p>
				</div>
				<span></span>
			</div>
			<div class="st-row">
				<span class="st-label" id="diagnostics-label">Run diagnostics</span>
				<span class="st-note">Keeps the full text-reading trace of each candidate.</span>
				<span class="st-end">
					<Switch
						bind:checked={form.run_diagnostics}
						label={form.run_diagnostics ? 'On' : 'Off'}
						testid="run-diagnostics"
					/>
				</span>
			</div>
		</section>

		<section class="st-card" aria-labelledby="gpu-process" data-testid="gpu-card">
			<div class="st-head"><h2 id="gpu-process">GPU process</h2></div>
			<div class="st-row">
				<label class="st-label" for="gpu-idle">Idle timeout</label>
				<div class="st-value">
					<span class="unit">
						<input
							id="gpu-idle"
							class="control st-number"
							type="number"
							min={NUMBER_BOUNDS.gpu_idle_seconds.min}
							max={NUMBER_BOUNDS.gpu_idle_seconds.max}
							step="1"
							bind:value={form.gpu_idle_seconds}
							aria-invalid={!idleValid}
							aria-describedby="gpu-idle-line"
							data-testid="gpu-idle"
						/>
						seconds
					</span>
					<p
						class="st-note line"
						id="gpu-idle-line"
						class:bad={!idleValid}
						data-testid="gpu-idle-line"
					>
						{idleValid
							? idleLine(form.gpu_idle_seconds)
							: `A whole number from ${NUMBER_BOUNDS.gpu_idle_seconds.min} to ${NUMBER_BOUNDS.gpu_idle_seconds.max}.`}
					</p>
				</div>
				<span></span>
			</div>
			<div class="st-row">
				<label class="st-label" for="gpu-memory">Memory limit</label>
				<div class="st-value">
					<span class="unit">
						<input
							id="gpu-memory"
							class="control st-number"
							type="number"
							min={NUMBER_BOUNDS.gpu_child_max_rss_mb.min}
							max={NUMBER_BOUNDS.gpu_child_max_rss_mb.max}
							step="1"
							bind:value={form.gpu_child_max_rss_mb}
							aria-invalid={!memoryValid}
							aria-describedby="gpu-memory-line"
							data-testid="gpu-memory"
						/>
						MiB
					</span>
					<p
						class="st-note line"
						id="gpu-memory-line"
						class:bad={!memoryValid}
						data-testid="gpu-memory-line"
					>
						{memoryValid
							? memoryLine(form.gpu_child_max_rss_mb)
							: `A whole number from ${NUMBER_BOUNDS.gpu_child_max_rss_mb.min} to ${NUMBER_BOUNDS.gpu_child_max_rss_mb.max}.`}
					</p>
				</div>
				<span></span>
			</div>
		</section>

		<NetworkCard {stored} bind:form bind:password {kept} bind:valid={networkValid} />
	</div>
	<SaveFooter
		{dirty}
		valid={idleValid && memoryValid && networkValid}
		{saving}
		note="Applies to the API at once and to the worker by its next job."
		onSave={save}
		onRevert={revert}
	/>
{/if}

<style>
	.line {
		margin: 8px 0 0;
	}
	.unit {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		color: var(--muted);
	}
	.unit .st-number {
		width: 96px;
	}
</style>
