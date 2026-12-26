<script lang="ts">
	import '../app.css';
	import '#lib/ui/controls.css';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import WorkerBadge from '#lib/features/jobs/WorkerBadge.svelte';
	import DeveloperModeBanner from '#lib/features/settings/DeveloperModeBanner.svelte';
	import { isPassPage, pass } from '#lib/features/review/pass.ts';
	import { tabFromParam } from '#lib/features/settings/settings.ts';
	import NoProfileDialog from '#lib/features/taste/NoProfileDialog.svelte';
	import { pressOnce } from '#lib/heldKey.ts';
	import { follow } from '#lib/poll.ts';
	import { standsAlone } from '#lib/shell.ts';
	import { developerMode, refreshAccess } from '#lib/stores/access.ts';
	import { connectionsAttention, refreshConnections } from '#lib/stores/connections.ts';
	import { refreshJumpStart } from '#lib/stores/jumpStart.ts';
	import { pendingReviews, refreshPendingReviews, reviewWait } from '#lib/stores/review.ts';
	import Nav from '#lib/ui/Nav.svelte';
	import Toasts from '#lib/ui/Toasts.svelte';
	import TopBar from '#lib/ui/TopBar.svelte';
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();

	const TITLES: Record<string, string> = {
		'/': 'Library',
		'/movies/[id]': 'Movie',
		'/review': 'Review',
		'/review/all': 'Review',
		'/review/[runId]': 'Review',
		'/taste': 'Taste',
		'/taste/map': 'Taste map',
		'/taste/evaluations/[id]': 'Blind evaluation',
		'/activity': 'Activity',
		'/settings': 'Settings',
		'/reference': 'UI reference'
	};

	const bare = $derived(standsAlone(page.route.id));

	/** Whether a card's rows stack (Row, Segmented): on a phone, and up to 1000 px where the
	 *  navigation beside the page leaves a card as narrow as on one. A page without it (setup)
	 *  has the room from 721 px. The window alone does not tell the two apart, and a card cannot
	 *  be a size container, since popups and toasts inside it are placed by the window. */
	const phone = new MediaQuery('max-width: 720px');
	const tablet = new MediaQuery('max-width: 1000px');
	const rows = $derived(phone.current || (tablet.current && !bare) ? 'stacked' : undefined);
	// The General tab's developer mode card says what the banner says; once is enough.
	const onGeneral = $derived(
		page.route.id === '/settings' && tabFromParam(page.url.searchParams.get('tab')) === 'general'
	);
	const route = $derived<string>(page.route.id ?? '');
	const nav = $derived([
		{
			href: '/',
			label: 'Library',
			icon: 'film',
			active: route === '/' || route.startsWith('/movies')
		},
		{
			href: '/review',
			label: 'Review',
			icon: 'eye',
			active: route.startsWith('/review'),
			count: $pendingReviews || null
		},
		{ href: '/taste', label: 'Taste', icon: 'taste', active: route.startsWith('/taste') },
		{ href: '/activity', label: 'Activity', icon: 'activity', active: route === '/activity' },
		{
			// With a connection failing, the entry opens the tab that shows it.
			href: $connectionsAttention ? '/settings?tab=connections' : '/settings',
			label: 'Settings',
			icon: 'settings',
			active: route === '/settings',
			alert: $connectionsAttention ? 'Connection issue' : null
		},
		// The shared components, for whoever builds a page.
		...($developerMode
			? [
					{
						href: '/reference',
						label: 'UI reference',
						icon: 'layers',
						active: route === '/reference'
					}
				]
			: [])
	]);

	// The Settings entry's mark, the access rules, and jump start: read when the shell first
	// shows (after sign-in, too: the sign-in page is bare, and the layout stays mounted), and
	// again after each save, check, or answer.
	$effect(() => {
		if (bare) return;
		untrack(() => {
			void refreshConnections();
			void refreshAccess();
			void refreshJumpStart();
		});
	});

	// The Review entry's number: read at the same moment, after each answer, and by itself,
	// since runs finish while any page is open. The Review list and the pages of a pass read the
	// list on the same rule and give the number, so there the entry and the list always say the
	// same.
	const passing = $derived(isPassPage(page.url));
	const listed = $derived(route === '/review' || passing);
	$effect(() => {
		if (bare || listed) return;
		const count = follow(refreshPendingReviews, reviewWait);
		void count.now();
		return count.stop;
	});

	// A "Review all" pass ends when a page outside it opens. The Review list ends it by itself,
	// once it has taken what the pass did last.
	$effect(() => {
		if (!passing && route !== '/review') pass.set(null);
	});
</script>

<svelte:window onkeydowncapture={pressOnce} />

{#if bare}
	<div class="alone" data-rows={rows}>{@render children()}</div>
{:else}
	<div class="app" data-rows={rows}>
		<aside><Nav items={nav} /></aside>
		<div class="main">
			<TopBar title={TITLES[route] ?? 'Marquee'}>
				{#snippet actions()}<WorkerBadge />{/snippet}
			</TopBar>
			<main>
				{#if $developerMode && !onGeneral}<DeveloperModeBanner />{/if}
				{@render children()}
			</main>
		</div>
	</div>
	<NoProfileDialog />
{/if}
<Toasts />

<style>
	/* Only carries the mark: the page inside is laid out as if it were not there. */
	.alone {
		display: contents;
	}
	.app {
		min-height: 100dvh;
		display: grid;
		grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
	}
	aside {
		border-right: 1px solid var(--line);
		background: var(--ink2);
		position: sticky;
		top: 0;
		height: 100dvh;
		overflow-y: auto;
	}
	.main {
		min-width: 0;
		display: flex;
		flex-direction: column;
	}
	main {
		padding: 20px 24px 48px;
		min-width: 0;
	}
	@media (max-width: 720px) {
		.app {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: auto 1fr;
		}
		aside {
			position: static;
			height: auto;
			overflow: visible;
			border-right: 0;
			border-bottom: 1px solid var(--line);
		}
		main {
			padding: 14px 12px 40px;
		}
	}
</style>
