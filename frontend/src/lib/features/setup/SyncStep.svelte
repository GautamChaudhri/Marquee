<script lang="ts">
	/** Step 5: the first library sync, followed to its end, then what it found; the API key
	 *  for scripts; and "Open Marquee", which marks setup finished. A sync already running
	 *  when the page opens (a reload) is followed, not queued again. */
	import { onDestroy, onMount, type Snippet } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import type { SystemInfo } from '#lib/api/types.ts';
	import { SyncNow } from '#lib/features/library/syncNow.svelte.ts';
	import { describeJob, isFinal } from '#lib/features/jobs/jobs.ts';
	import ApiKeyCard from '#lib/features/settings/ApiKeyCard.svelte';
	import { developerMode, refreshAccess } from '#lib/stores/access.ts';
	import Button from '#lib/ui/Button.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import StepFooter from './StepFooter.svelte';

	let {
		onBack,
		taste
	}: {
		onBack: () => void;
		/** The taste profile's panel, once the sync is done. */
		taste?: Snippet<[{ synced: boolean }]>;
	} = $props();

	let system = $state<SystemInfo | null>(null);
	let keyHint = $state<string | null>(null);
	let error = $state<string | null>(null);
	let finishing = $state(false);
	let refused = $state<string | null>(null);

	const STATE_WORDS = {
		queued: 'Queued',
		running: 'Running',
		succeeded: 'Done',
		failed: 'Failed',
		cancelled: 'Canceled'
	} as const;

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
		// A full load: the server then sees setup finished and serves the library.
		window.location.assign('/');
	}

	onMount(() => {
		void refreshAccess();
		void (async () => {
			const settings = await call(api.GET('/api/settings'));
			if (settings.ok) keyHint = settings.data.api_key_hint;
			await readSystem();
			const last = system?.last_sync;
			if (last && !isFinal(last.state)) start();
		})();
	});
	onDestroy(() => sync.stop());
</script>

<section class="st-card" aria-labelledby="library-sync">
	<div class="st-head">
		<h2 id="library-sync">Library sync</h2>
		<span class="st-end">
			<Button
				variant={queued ? 'secondary' : 'primary'}
				busy={sync.syncing}
				disabled={!system}
				onclick={start}
				data-testid="setup-sync">Sync now</Button
			>
		</span>
	</div>
	{#if error}
		<Notice tone="bad" message="Failed to load: {error}" />
	{:else}
		<div class="st-row">
			<span class="st-label">Sync</span>
			<span class="st-value" data-testid="setup-sync-state">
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
			<span></span>
		</div>
		{#if synced && system}
			<div class="st-row">
				<span class="st-label">Movies</span>
				<span class="st-value" data-testid="setup-movies">{system.library.movies_with_file}</span>
				<span></span>
			</div>
			<div class="st-row">
				<span class="st-label">Posters in library</span>
				<span class="st-value" data-testid="setup-posters">{posters}</span>
				<span></span>
			</div>
		{/if}
	{/if}
</section>

{@render taste?.({ synced })}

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
	note={queued ? null : 'Missing: library sync.'}
	testid="setup-open"
/>
