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
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import { developerMode } from '#lib/stores/access.ts';
	import { applyInterface, themeChoice } from '#lib/stores/theme.ts';
	import AccountCard from './AccountCard.svelte';
	import ApiKeyCard from './ApiKeyCard.svelte';
	import DeveloperModeCard from './DeveloperModeCard.svelte';
	import InterfaceCard from './InterfaceCard.svelte';
	import NetworkCard from './NetworkCard.svelte';
	import SaveFooter from './SaveFooter.svelte';
	import {
		boundsLine,
		changes,
		GENERAL_KEYS,
		idleLine,
		LOG_LEVEL_LINES,
		LOG_LEVELS,
		memoryLine,
		NUMBER_BOUNDS,
		NUMBER_WIDTH,
		passwordSent,
		validNumber,
		type ProxyPasswordForm
	} from './settings.ts';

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
	<Notice tone="bad" message="Failed to load: {error}" onRetry={load} />
{:else if !form || !stored}
	<Notice tone="loading" message="Loading…" />
{:else}
	<AccountCard />
	<ApiKeyCard hint={keyHint} hidden={$developerMode} />
	<DeveloperModeCard onsaved={(info) => (keyHint = info.api_key_hint)} />
	<InterfaceCard bind:form />

	<Card labelledby="logging" testid="logging-card">
		<CardHead title="Logging" id="logging" />
		<Row
			label="Log level"
			labelId="log-level-label"
			note={LOG_LEVEL_LINES[form.log_level]}
			noteTestid="log-level-line"
		>
			<Segmented
				name="log-level"
				options={LOG_LEVELS}
				bind:value={form.log_level}
				labelledby="log-level-label"
				testid="log-level"
			/>
		</Row>
		<Row label="Run diagnostics" note="Kept: Full text-reading trace of each candidate">
			{#snippet end()}
				<Switch
					bind:checked={form!.run_diagnostics}
					label={form!.run_diagnostics ? 'On' : 'Off'}
					testid="run-diagnostics"
				/>
			{/snippet}
		</Row>
	</Card>

	<Card labelledby="gpu-process" testid="gpu-card">
		<CardHead title="GPU process" id="gpu-process" />
		<Row
			label="Idle timeout"
			for="gpu-idle"
			note={idleValid ? idleLine(form.gpu_idle_seconds) : null}
			noteTestid="gpu-idle-line"
			error={idleValid ? null : boundsLine('gpu_idle_seconds')}
			errorTestid="gpu-idle-line"
		>
			<span class="unit">
				<TextField
					type="number"
					min={NUMBER_BOUNDS.gpu_idle_seconds.min}
					max={NUMBER_BOUNDS.gpu_idle_seconds.max}
					step="1"
					bind:value={form.gpu_idle_seconds}
					width={NUMBER_WIDTH}
					data-testid="gpu-idle"
				/>
				seconds
			</span>
		</Row>
		<Row
			label="Memory limit"
			for="gpu-memory"
			note={memoryValid ? memoryLine(form.gpu_child_max_rss_mb) : null}
			noteTestid="gpu-memory-line"
			error={memoryValid ? null : boundsLine('gpu_child_max_rss_mb')}
			errorTestid="gpu-memory-line"
		>
			<span class="unit">
				<TextField
					type="number"
					min={NUMBER_BOUNDS.gpu_child_max_rss_mb.min}
					max={NUMBER_BOUNDS.gpu_child_max_rss_mb.max}
					step="1"
					bind:value={form.gpu_child_max_rss_mb}
					width={NUMBER_WIDTH}
					data-testid="gpu-memory"
				/>
				MiB
			</span>
		</Row>
	</Card>

	<NetworkCard {stored} bind:form bind:password {kept} bind:valid={networkValid} />
	<SaveFooter
		{dirty}
		valid={idleValid && memoryValid && networkValid}
		{saving}
		note="Applies to: API immediately, worker from its next job"
		onSave={save}
		onRevert={revert}
	/>
{/if}

<style>
	.unit {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		color: var(--muted);
	}
</style>
