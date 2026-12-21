<script lang="ts">
	/** First-run setup: the sign, then one step at a time (Welcome, then five numbered steps).
	 *  The step is in the address (`?step=`) so Back and a link work; a reload lands on the
	 *  step asked for only when every step before it is done, else on the first whose needs
	 *  are unmet. An installation set up before accounts existed sees the account step only.
	 *  Edits a card has not saved are asked about before moving to another step or away.
	 *
	 *  Who reaches this page is decided in hooks.server.ts. */
	import { beforeNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { api, call } from '#lib/api/client.ts';
	import '#lib/features/settings/settings-rows.css';
	import AccountStep from '#lib/features/setup/AccountStep.svelte';
	import LibraryStep from '#lib/features/setup/LibraryStep.svelte';
	import MarqueeSign from '#lib/features/setup/MarqueeSign.svelte';
	import PostersStep from '#lib/features/setup/PostersStep.svelte';
	import SourcesStep from '#lib/features/setup/SourcesStep.svelte';
	import SyncStep from '#lib/features/setup/SyncStep.svelte';
	import WelcomeStep from '#lib/features/setup/WelcomeStep.svelte';
	import {
		boardLine,
		hrefFor,
		landing,
		next,
		previous,
		REQUIREMENTS,
		stepFromParam,
		stepIndex,
		type Requirement,
		type SetupStep
	} from '#lib/features/setup/steps.ts';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import type { ActionData, PageData } from './$types';

	let { data, form }: { data: PageData; form: ActionData } = $props();

	let missing = $state<Requirement[] | null>(null);
	let stateError = $state<string | null>(null);
	let dirty = $state(false);
	/** Where to go once the visitor agrees to lose the edits; null while nothing is asked. */
	let pending = $state<string | null>(null);
	let chase = $state(0);
	let shownIndex = -1;

	const asked = $derived(stepFromParam(page.url.searchParams.get('step')));
	const step = $derived<SetupStep | null>(
		data.updatedInstall ? 'account' : missing === null ? null : landing(asked, missing)
	);
	const board = $derived(data.updatedInstall ? 'Account' : boardLine(step ?? 'welcome'));

	/** Read what setup still needs. Before the account exists nothing can be read, and
	 *  nothing past the account step can open anyway. */
	async function readState() {
		if (!data.accountExists) {
			missing = [...REQUIREMENTS];
			return;
		}
		const result = await call(api.GET('/api/setup/state'));
		if (result.ok) {
			missing = result.data.missing;
			stateError = null;
		} else {
			stateError = result.message;
		}
	}

	// Again whenever the account comes to exist (made here: the page stays mounted). What
	// was read before no longer holds, and must not decide the step meanwhile.
	$effect(() => {
		void data.accountExists;
		untrack(() => {
			missing = null;
			void readState();
		});
	});

	// The address names the step shown, so a reload and Back agree with the page.
	$effect(() => {
		const shown = step;
		if (shown === null || data.updatedInstall) return;
		untrack(() => {
			if (asked !== shown) void goto(hrefFor(shown), { replace: true, reset: false });
		});
	});

	// The bulbs chase again each time a step is completed (the page moves forward).
	$effect(() => {
		const index = step === null ? -1 : stepIndex(step);
		untrack(() => {
			if (shownIndex >= 0 && index > shownIndex) chase += 1;
			shownIndex = index;
		});
	});

	function go(target: SetupStep | null) {
		if (target) void goto(hrefFor(target));
	}

	function forward() {
		if (step) go(next(step));
	}

	function back() {
		if (step) go(previous(step));
	}

	beforeNavigate((navigation) => {
		if (!dirty || pending !== null) return;
		if (navigation.type === 'leave') {
			// Closing or reloading the page: only the browser's own question can ask.
			navigation.cancel();
			return;
		}
		const to = navigation.to?.url;
		if (!to) return;
		navigation.cancel();
		pending = `${to.pathname}${to.search}`;
	});

	async function discard() {
		const target = pending;
		dirty = false;
		pending = null;
		if (target) await goto(target);
	}
</script>

<svelte:head>
	<title>Setup · Marquee</title>
</svelte:head>

<main class="setup">
	<div class="column">
		<MarqueeSign {board} {chase} />

		{#if stateError}
			<Notice tone="bad" message="Failed to load: {stateError}" />
		{:else if step === null || missing === null}
			<Notice tone="loading" message="Loading…" />
		{:else if step === 'welcome'}
			<WelcomeStep onNext={forward} />
		{:else if step === 'account'}
			<AccountStep
				accountExists={data.accountExists}
				keyNeeded={data.keyNeeded}
				refusal={form ?? null}
				onBack={data.updatedInstall ? null : back}
				onNext={forward}
			/>
		{:else if step === 'library'}
			<LibraryStep {missing} bind:dirty onChanged={readState} onBack={back} onNext={forward} />
		{:else if step === 'sources'}
			<SourcesStep {missing} bind:dirty onChanged={readState} onBack={back} onNext={forward} />
		{:else if step === 'posters'}
			<PostersStep bind:dirty onBack={back} onNext={forward} />
		{:else}
			<SyncStep onBack={back} />
		{/if}
	</div>
</main>

<ConfirmDialog
	open={pending !== null}
	title="Discard changes?"
	message="Unsaved changes will be lost."
	confirmLabel="Discard"
	cancelLabel="Keep editing"
	tone="bad"
	onConfirm={discard}
	onCancel={() => (pending = null)}
/>

<style>
	.setup {
		min-height: 100vh;
		padding: 32px 16px 56px;
	}
	/* One column: a step reads top to bottom, and its cards are the Settings page's own. */
	.column {
		width: 100%;
		max-width: 760px;
		margin: 0 auto;
		display: flex;
		flex-direction: column;
		gap: 16px;
	}
	@media (max-width: 480px) {
		.setup {
			padding: 14px 12px 40px;
		}
	}
</style>
