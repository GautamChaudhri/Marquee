<script lang="ts">
	/** Step 5: the first library sync, followed to its end, then what it found; the first taste
	 *  profile, or jump start; the API key for scripts; and "Open Marquee", which marks setup
	 *  finished. A sync already running when the page opens (a reload) is followed, not queued
	 *  again. */
	import { onDestroy, onMount } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SystemInfo } from '#lib/api/types.ts';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { describeJob, isFinal, STATE_WORDS } from '#lib/features/jobs/jobs.ts';
	import FirstProfile from '#lib/features/jump-start/FirstProfile.svelte';
	import ApiKeyCard from '#lib/features/settings/ApiKeyCard.svelte';
	import { developerMode, refreshAccess } from '#lib/stores/access.ts';
	import { jumpStart } from '#lib/stores/jumpStart.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import Row from '#lib/ui/Row.svelte';
	import StepFooter from './StepFooter.svelte';

	let { onBack }: { onBack: () => void } = $props();

	let system = $state<SystemInfo | null>(null);
	let keyHint = $state<string | null>(null);
	let error = $state<string | null>(null);
	let finishing = $state(false);
	let refused = $state<string | null>(null);

	const sync = new SyncNow();
	const syncState = $derived(sync.job?.state ?? system?.last_sync?.state ?? null);
	const queued = $derived(syncState !== null);
	const synced = $derived(syncState === 'succeeded');
	const posters = $derived(
		system
			? Object.values(system.library.posters).reduce((sum: number, count: number) => sum + count, 0)
			: 0
	);

	async function readSystem() {
		error = null;
		const result = await call(api.GET('/api/system'));
		if (result.ok) system = result.data;
		else error = result.message;
	}

	function start() {
		void sync.start(() => void readSystem());
	}

	async function finish() {
		finishing = true;
		refused = null;
		const result = await call(api.POST('/api/setup/complete'));
		if (!result.ok) {
			finishing = false;
			refused = result.message;
			return;
		}
		// A full load: the server then sees setup finished and serves the app. Jump start's
		// posters are chosen on the Review page.
		window.location.assign($jumpStart?.state === 'active' ? '/review' : '/');
	}

	/** Read what the step shows, and follow a sync found under way. */
	async function load() {
		error = null;
		void refreshAccess();
		const settings = await call(api.GET('/api/settings'));
		if (settings.ok) keyHint = settings.data.api_key_hint;
		await readSystem();
		const last = system?.last_sync;
		if (last && !isFinal(last.state) && !sync.syncing) start();
	}

	onMount(() => void load());
	onDestroy(() => sync.stop());
</script>

<Card labelledby="library-sync">
	<CardHead title="Library sync" id="library-sync">
		{#snippet actions()}
			<Button busy={sync.syncing} disabled={!system} onclick={start} data-testid="setup-sync"
				>Sync now</Button
			>
		{/snippet}
	</CardHead>
	{#if error}
		<Notice plain tone="bad" message="Failed to load: {error}" onRetry={() => void load()} />
	{:else}
		<Row label="Status">
			<span data-testid="setup-sync-state">
				{#if sync.job}
					{describeJob(sync.job)}
				{:else if system?.last_sync}
					{STATE_WORDS[system.last_sync.state]}
				{:else if system}
					Not run
				{:else}
					…
				{/if}
			</span>
		</Row>
		{#if sync.note}<Notice plain tone="bad" message={sync.note} testid="setup-sync-note" />{/if}
		{#if synced && system}
			<Row label="Movies with a file">
				<span data-testid="setup-movies">{system.library.movies_with_file}</span>
			</Row>
			<Row label="Posters in library"><span data-testid="setup-posters">{posters}</span></Row>
		{/if}
	{/if}
</Card>

<FirstProfile place="setup" {synced} />

{#if keyHint !== null}
	<ApiKeyCard hint={keyHint} hidden={$developerMode} />
{/if}

{#if refused}<Notice tone="bad" message={refused} />{/if}

<StepFooter
	label="Open Marquee"
	{onBack}
	onNext={() => void finish()}
	disabled={!queued}
	busy={finishing}
	note={queued ? null : 'Missing: Library sync'}
	testid="setup-open"
/>
