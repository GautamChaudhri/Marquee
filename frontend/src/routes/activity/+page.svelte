<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, tick } from 'svelte';
	import { get } from 'svelte/store';
	import { SvelteSet } from 'svelte/reactivity';
	import { api, call } from '#lib/api/client.ts';
	import type { Job, JobEvent, JobSummary, ScheduleState, WorkerInfo } from '#lib/api/types.ts';
	import ActivityTiles from '#lib/features/jobs/ActivityTiles.svelte';
	import {
		type ActivityView,
		type BatchChildren,
		type DetailAction,
		byDay,
		kindsFor,
		paramsFromView,
		STATE_CHIP_STATES,
		stateChip,
		viewFromParams
	} from '#lib/features/jobs/activity.ts';
	import {
		FEED_EVERY_MS,
		FEED_LIMIT,
		JOB_PAGE_SIZE,
		LIST_EVERY_MS,
		MOMENT_RETRIES,
		digestFeed,
		momentGaps
	} from '#lib/features/jobs/feed.ts';
	import JobDetail from '#lib/features/jobs/JobDetail.svelte';
	import JobTable from '#lib/features/jobs/JobTable.svelte';
	import { KIND_NAMES, describeJob } from '#lib/features/jobs/jobs.ts';
	import StatusPanel from '#lib/features/jobs/StatusPanel.svelte';
	import UpNext from '#lib/features/jobs/UpNext.svelte';
	import { poll } from '#lib/poll.ts';
	import { mayRun } from '#lib/stores/tasteProfile.ts';
	import { toast } from '#lib/stores/toast.ts';
	import {
		applyWorkerRead,
		beginWorkerRead,
		canApplyWorkerRead,
		readWorkerThrough,
		worker as workerStore
	} from '#lib/stores/worker.ts';
	import Button from '#lib/ui/Button.svelte';
	import Chip from '#lib/ui/Chip.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import SearchField from '#lib/ui/SearchField.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';

	const CHILD_PAGE = 50;
	const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

	const view = $derived(viewFromParams(page.url.searchParams, KIND_NAMES));
	const chip = $derived(stateChip(view.states));
	const searching = $derived(view.q.trim() !== '');

	// The worker as the shared read gives it: the top bar's badge shows the same.
	const workerInfo = $derived($workerStore.info);
	const unreachable = $derived($workerStore.unreachable);
	let summary = $state<JobSummary | null>(null);
	let schedules = $state<ScheduleState[] | null>(null);
	let jobs = $state<Job[]>([]);
	let total = $state<number | null>(null);
	let listError = $state<string | null>(null);
	const open = new SvelteSet<number>();
	let children = $state<Record<number, BatchChildren>>({});
	let parents = $state<Record<number, Job>>({});
	let detail = $state<Job | null>(null);
	let detailError = $state<string | null>(null);
	let events = $state<JobEvent[] | null>(null);
	let eventsError = $state<string | null>(null);
	/** What is being asked of a job now, by its id: its buttons wait, wherever they are. */
	let busy = $state<Record<number, DetailAction>>({});
	/** The batch the open question is about. */
	let cancelling = $state<Job | null>(null);
	let side = $state<HTMLDivElement>();
	let now = $state(Date.now());
	let cursor: number | null = null;
	let listToken = 0;
	/** The batch of every child job the page has seen: an event about a child means its
	 *  batch's counts moved, whether the child is shown or not. */
	const parentOf: Record<number, number> = {};

	const pages = $derived(total === null ? 1 : Math.max(1, Math.ceil(total / JOB_PAGE_SIZE)));
	const groups = $derived(byDay(jobs, timeZone));
	const typical = $derived(summary?.typical_seconds ?? {});
	const filtered = $derived(
		view.states.length > 0 || view.kinds.length > 0 || view.type !== null || searching
	);

	// What the search field shows: the address's text, then what is typed until it is sent.
	let search = $derived(view.q);

	function go(changes: Partial<ActivityView>) {
		const params = paramsFromView({ ...view, ...changes });
		return goto(params.size ? `?${params}` : '/activity', {
			reset: false,
			replace: 'page' in changes && !('q' in changes) ? false : true
		});
	}

	function hrefFor(job: Job): string {
		return `?${paramsFromView({ ...view, job: job.id })}`;
	}

	// ── Reads ────────────────────────────────────────────────────────────

	/** The worker and every open batch's movies, read together and shown in the same tick,
	 *  so the panel, the badge, and the rows tell one moment. While the page is open the top
	 *  bar's poll reads through here too. Rows read for a worker answer that is no longer
	 *  shown (a newer one already is) are dropped; the next read brings them. */
	async function readWorker() {
		const readBoth = async () => {
			const read = beginWorkerRead();
			const result = await read.answer;
			// The movies of every batch open now are asked once the worker has answered, so
			// they are never older than it (a batch opened while it was asked is among them).
			const loads = await Promise.all([...open].map((id) => loadChildren(id, 'again')));
			return { read, result, loads };
		};
		let { read, result, loads } = await readBoth();
		// As in the feed: a movie can start or end between the two answers; read again.
		for (let retry = 0; retry < MOMENT_RETRIES && result.ok; retry += 1) {
			const fresh = loads.flatMap((load) => load.items);
			if (momentGaps(result.data.active, rowsWith([], fresh)).length === 0) break;
			({ read, result, loads } = await readBoth());
		}
		if (!canApplyWorkerRead(read.seq)) return;
		for (const load of loads) load.show();
		if (applyWorkerRead(read.seq, result) && result.ok) await afterWorker(result.data);
	}

	/** The running jobs' batches, read again: the strip shows their place and counts. */
	async function afterWorker(info: WorkerInfo) {
		for (const job of info.active) if (job.parent_id !== null) parentOf[job.id] = job.parent_id;
		await readParents(
			info.active.map((job) => job.parent_id),
			true
		);
	}

	async function readSummary() {
		const result = await call(
			api.GET('/api/jobs/summary', { params: { query: { tz: timeZone } } })
		);
		if (result.ok) summary = result.data;
	}

	async function readSchedules() {
		const result = await call(api.GET('/api/settings'));
		if (result.ok) schedules = result.data.schedules;
	}

	async function readList(current: ActivityView = view) {
		const token = ++listToken;
		const kinds = kindsFor(current, KIND_NAMES);
		const result = await call(
			api.GET('/api/jobs', {
				params: {
					query: {
						page: current.page,
						page_size: JOB_PAGE_SIZE,
						top_level: !current.q.trim(),
						...(current.states.length ? { state: current.states } : {}),
						...(kinds.length ? { kind: kinds } : {}),
						...(current.q.trim() ? { q: current.q.trim() } : {})
					}
				}
			})
		);
		if (token !== listToken) return;
		if (!result.ok) {
			listError = result.message;
			return;
		}
		listError = null;
		jobs = result.data.items;
		total = result.data.total;
		await readParents(jobs.map((job) => job.parent_id));
	}

	/** The batches of jobs shown on their own: read the ones not yet known, and the running
	 *  ones again (their counts move); with `all`, every one of them again. */
	async function readParents(ids: (number | null)[], all = false) {
		const wanted = [...new Set(ids.filter((id): id is number => id !== null))].filter(
			(id) => all || !parents[id] || parents[id].state === 'running'
		);
		await Promise.all(wanted.map((id) => readJob(id)));
	}

	/** One page of a batch's movies, oldest first: the order they run, so the finished ones
	 *  come first, then the running one, then the queued ones. */
	async function childPage(parentId: number, pageNo: number) {
		return call(
			api.GET('/api/jobs', {
				params: {
					query: { parent_id: parentId, order: 'oldest', page: pageNo, page_size: CHILD_PAGE }
				}
			})
		);
	}

	/** A batch's movies: the first page when it opens, the next with `more`. With `again`, every
	 *  page loaded so far is read anew, so a refresh keeps what "Load more" brought in. */
	async function readChildren(parentId: number, how: 'first' | 'more' | 'again' = 'first') {
		(await loadChildren(parentId, how)).show();
		// Rows read on their own (a batch opened, "Load more") can tell a later moment than
		// the worker shown: then read the worker and the rows again, together.
		const info = get(workerStore).info;
		if (info && momentGaps(info.active, rowsWith([])).length > 0) await readWorker();
	}

	/** Read a batch's movies (as `readChildren` says) and return what shows them, so a caller
	 *  can show them beside the worker's answer in the same tick. */
	async function loadChildren(
		parentId: number,
		how: 'first' | 'more' | 'again' = 'first'
	): Promise<{ items: Job[]; show: () => void }> {
		const known = children[parentId];
		const loaded = known ? Math.max(1, Math.ceil(known.items.length / CHILD_PAGE)) : 1;
		const pageNos =
			how === 'more' && known
				? [Math.floor(known.items.length / CHILD_PAGE) + 1]
				: how === 'again'
					? Array.from({ length: loaded }, (_, n) => n + 1)
					: [1];
		children[parentId] = {
			items: known?.items ?? [],
			total: known?.total ?? 0,
			// Reading the same rows again is not waited for, and says nothing of a request that is.
			loading: how !== 'again' || (known?.loading ?? false),
			// A failure stands until an answer replaces it, so it is not announced again.
			error: known?.error ?? null
		};
		const results = await Promise.all(pageNos.map((pageNo) => childPage(parentId, pageNo)));
		const fresh = results.flatMap((result) => (result.ok ? result.data.items : []));
		const show = () => {
			const current = children[parentId];
			const failed = results.find((result) => !result.ok);
			const loading = how === 'again' && current.loading;
			if (failed && !failed.ok) {
				children[parentId] = { ...current, loading, error: failed.message };
				return;
			}
			const pages = results.flatMap((result) => (result.ok ? [result.data] : []));
			const read = pages.flatMap((data) => data.items);
			// Rows "Load more" brought while these were read again stay.
			const items =
				how === 'more'
					? [...current.items, ...read]
					: how === 'again'
						? [...read, ...current.items.slice(read.length)]
						: read;
			for (const job of read) parentOf[job.id] = parentId;
			children[parentId] = {
				items: items.filter(
					(job, index) => items.findIndex((other) => other.id === job.id) === index
				),
				total: pages.at(-1)?.total ?? current.total,
				loading,
				error: null
			};
		};
		return { items: fresh, show };
	}

	async function readEvents(jobId: number) {
		const result = await call(
			api.GET('/api/jobs/{job_id}/events', { params: { path: { job_id: jobId } } })
		);
		if (view.job !== jobId) return;
		eventsError = result.ok ? null : result.message;
		if (result.ok) events = result.data.items;
	}

	function fetchJob(jobId: number) {
		return call(api.GET('/api/jobs/{job_id}', { params: { path: { job_id: jobId } } }));
	}

	/** Put a read job where the page shows it, or say the open one could not be read. */
	function placeAnswer(jobId: number, result: Awaited<ReturnType<typeof fetchJob>>) {
		if (!result.ok) {
			if (view.job === jobId) detailError = result.message;
			return null;
		}
		place(result.data);
		return result.data;
	}

	/** Read one job again and put it wherever the page shows it. */
	async function readJob(jobId: number): Promise<Job | null> {
		return placeAnswer(jobId, await fetchJob(jobId));
	}

	function place(job: Job) {
		if (job.parent_id !== null) parentOf[job.id] = job.parent_id;
		jobs = jobs.map((row) => (row.id === job.id ? job : row));
		if (job.parent_id !== null && children[job.parent_id]) {
			const kids = children[job.parent_id];
			children[job.parent_id] = {
				...kids,
				items: kids.items.map((row) => (row.id === job.id ? job : row))
			};
		}
		if (job.job_class === 'batch') parents[job.id] = job;
		if (view.job === job.id) {
			detail = job;
			detailError = null;
		}
	}

	const listKey = $derived(
		`${view.states.join(',')}|${view.kinds.join(',')}|${view.type}|${view.q}|${view.page}`
	);
	$effect(() => {
		void listKey;
		void readList(viewFromParams(page.url.searchParams, KIND_NAMES));
	});

	$effect(() => {
		const jobId = view.job;
		detail = null;
		events = null;
		detailError = null;
		eventsError = null;
		if (jobId === null) return;
		void readJob(jobId);
		void readEvents(jobId);
	});

	// ── The feed ─────────────────────────────────────────────────────────

	async function feedEnd(): Promise<number | null> {
		const result = await call(api.GET('/api/jobs/events', { params: { query: { tail: true } } }));
		return result.ok ? result.data.next_after : null;
	}

	/** Every shown row (the list and the open batches' movies), with fresh reads over them. */
	function rowsWith(answers: Awaited<ReturnType<typeof fetchJob>>[], fresh: Job[] = []): Job[] {
		const rows: Record<number, Job> = {};
		for (const job of jobs) rows[job.id] = job;
		for (const id of open) for (const job of children[id]?.items ?? []) rows[job.id] = job;
		for (const job of fresh) rows[job.id] = job;
		for (const answer of answers) if (answer.ok) rows[answer.data.id] = answer.data;
		return Object.values(rows);
	}

	function shownIds(): number[] {
		const ids = jobs.map((job) => job.id);
		for (const id of open) ids.push(...(children[id]?.items.map((job) => job.id) ?? []));
		if (view.job !== null) ids.push(view.job);
		return ids;
	}

	async function readFeed() {
		if (cursor === null) {
			cursor = await feedEnd();
			return;
		}
		const result = await call(
			api.GET('/api/jobs/events', { params: { query: { after: cursor, limit: FEED_LIMIT } } })
		);
		if (!result.ok || result.data.items.length === 0) return;
		cursor = result.data.next_after;
		const { reread, listChanged } = digestFeed(result.data.items, shownIds());
		// A batch's counts move with its children, whose events name only themselves: read
		// again every running batch shown, and the batch of any child the feed names (a batch
		// already finished too, when a child of it is retried).
		const batches = [...jobs, ...Object.values(parents)]
			.filter((job) => job.job_class === 'batch' && job.state === 'running')
			.map((job) => job.id);
		const named = result.data.items.flatMap((event) => parentOf[event.job_id] ?? []);
		let ids = [...new Set([...reread, ...batches, ...named])];
		// The worker and the jobs are read together and shown at once, so the strip and the
		// rows never tell two moments apart. They are separate answers: the jobs are asked
		// once the worker has answered, so a row is never older than the worker, and when the
		// two still disagree (a job started or ended in between) the jobs they disagree on are
		// read again with the worker before anything is shown.
		let read = beginWorkerRead();
		let workerAnswer = await read.answer;
		let answers = await Promise.all(ids.map((id) => fetchJob(id)));
		for (let retry = 0; retry < MOMENT_RETRIES && workerAnswer.ok; retry += 1) {
			const gaps = momentGaps(workerAnswer.data.active, rowsWith(answers));
			if (gaps.length === 0) break;
			ids = [...new Set([...ids, ...gaps])];
			read = beginWorkerRead();
			workerAnswer = await read.answer;
			answers = await Promise.all(ids.map((id) => fetchJob(id)));
		}
		if (!canApplyWorkerRead(read.seq)) return;
		ids.forEach((id, index) => placeAnswer(id, answers[index]));
		const shown = applyWorkerRead(read.seq, workerAnswer);
		if (view.job !== null && reread.includes(view.job)) await readEvents(view.job);
		if (listChanged) await Promise.all([readList(), readSummary()]);
		if (shown && workerAnswer.ok) await afterWorker(workerAnswer.data);
	}

	onMount(() => {
		const stopFeed = poll(readFeed, FEED_EVERY_MS);
		let first = true;
		const stopList = poll(async () => {
			if (first) {
				first = false;
				await Promise.all([readWorker(), readSummary(), readSchedules()]);
				return;
			}
			// readWorker reads the open batches' movies with the worker, and shows them together.
			await Promise.all([readList(), readWorker(), readSummary(), readSchedules()]);
			if (view.job !== null) await Promise.all([readJob(view.job), readEvents(view.job)]);
		}, LIST_EVERY_MS);
		const clock = setInterval(() => (now = Date.now()), 1000);
		const unpair = readWorkerThrough(readWorker);
		return () => {
			stopFeed();
			stopList();
			clearInterval(clock);
			clearTimeout(searchTimer);
			unpair();
		};
	});

	/** The page is gone: an answer that comes now has nothing left to say it on. */
	let left = false;
	onMount(() => () => (left = true));

	// ── Acts ─────────────────────────────────────────────────────────────

	async function afterChange(job: Job) {
		place(job);
		await Promise.all([readWorker(), readList(), readSummary()]);
		if (view.job === job.id) await readEvents(job.id);
	}

	const RUN_KINDS = ['poster_run', 'poster_run_masked'];

	/** Only a retried run needs the taste profile. */
	async function mayRetry(job: Job): Promise<boolean> {
		return !RUN_KINDS.includes(job.kind) || (await mayRun());
	}

	async function retry(job: Job) {
		if (!(await mayRetry(job)) || left) return;
		const result = await call(
			api.POST('/api/jobs/{job_id}/retry', { params: { path: { job_id: job.id } } })
		);
		if (left) return;
		if (!result.ok) {
			toast(`Not queued: ${result.message}`, 'bad');
			return;
		}
		toast(`Job ${result.data.id}: Queued`, 'good');
		await afterChange(result.data);
	}

	async function dismiss(job: Job) {
		const result = await call(
			api.POST('/api/jobs/{job_id}/dismiss', { params: { path: { job_id: job.id } } })
		);
		if (left) return;
		if (!result.ok) {
			toast(`Not dismissed: ${result.message}`, 'bad');
			return;
		}
		toast(`Job ${result.data.id}: Dismissed`, 'good');
		await afterChange(result.data);
	}

	async function cancel(job: Job) {
		const result = await call(
			api.POST('/api/jobs/{job_id}/cancel', { params: { path: { job_id: job.id } } })
		);
		if (left) return;
		if (!result.ok) {
			toast(`Not canceled: ${result.message}`, 'bad');
			return;
		}
		toast(`Job ${result.data.id}: ${describeJob(result.data)}`, 'good');
		await afterChange(result.data);
		if (open.has(job.id)) await readChildren(job.id, 'again');
	}

	async function retryFailed(batch: Job) {
		const failed: Job[] = [];
		for (let pageNo = 1; pageNo <= 20; pageNo += 1) {
			const result = await call(
				api.GET('/api/jobs', {
					params: {
						query: { parent_id: batch.id, state: ['failed'], page: pageNo, page_size: 200 }
					}
				})
			);
			if (left) return;
			if (!result.ok) {
				toast(`Not queued: ${result.message}`, 'bad');
				return;
			}
			failed.push(...result.data.items);
			for (const job of result.data.items) parentOf[job.id] = batch.id;
			if (failed.length >= result.data.total) break;
		}
		if (failed[0] && (!(await mayRetry(failed[0])) || left)) return;
		let queued = 0;
		for (const job of failed) {
			const result = await call(
				api.POST('/api/jobs/{job_id}/retry', { params: { path: { job_id: job.id } } })
			);
			if (result.ok) queued += 1;
		}
		if (left) return;
		toast(`Retried: ${queued} of ${failed.length}`, queued === failed.length ? 'good' : 'bad');
		await readJob(batch.id);
		await Promise.all([readWorker(), readSummary()]);
		if (open.has(batch.id)) await readChildren(batch.id, 'again');
	}

	/** Ask one thing of a job. A job is asked one thing at a time, from whichever of its
	 *  buttons: in its row, its issue, or its panel. */
	async function act(action: DetailAction, job: Job) {
		if (busy[job.id]) return;
		if (action === 'cancel' && job.job_class === 'batch' && cancelling?.id !== job.id) {
			cancelling = job;
			return;
		}
		const pressed = document.activeElement;
		busy[job.id] = action;
		try {
			if (action === 'cancel') await cancel(job);
			else if (action === 'retry') await retry(job);
			else if (action === 'dismiss') await dismiss(job);
			else await retryFailed(job);
		} finally {
			delete busy[job.id];
			if (cancelling?.id === job.id) cancelling = null;
			await keepFocus(job.id, pressed);
		}
	}

	/** A button that did its work is often gone afterwards: the focus then goes to its job, not
	 *  to the top of the page. It is left alone when it is somewhere else already. */
	async function keepFocus(jobId: number, pressed: Element | null) {
		await tick();
		if (document.activeElement !== document.body) return;
		if (pressed instanceof HTMLElement && pressed.isConnected) pressed.focus();
		if (document.activeElement !== document.body) return;
		if (view.job === jobId) side?.focus();
		else rowLink(jobId)?.focus();
	}

	function rowLink(jobId: number): HTMLElement | null {
		return document.querySelector<HTMLElement>(`tr[data-job="${jobId}"] .id a`);
	}

	/** Where a job's row stands in the window, when it is in sight. */
	function rowTop(jobId: number): number | null {
		const top = rowLink(jobId)?.getBoundingClientRect().top ?? -1;
		return top >= 0 && top < window.innerHeight ? top : null;
	}

	/** The rows change their height as a job opens and closes beside them: the row that was
	 *  pressed stays where it was. */
	function keepRow(jobId: number, before: number | null) {
		const after = rowLink(jobId)?.getBoundingClientRect().top;
		if (before !== null && after !== undefined) window.scrollBy(0, after - before);
	}

	/** A job opens beside the list. Where there is no room beside it, it opens above, out of
	 *  sight of the row that was pressed: then the page goes to it. */
	let toShow: { id: number; top: number | null } | null = null;
	function opening(job: Job, e: MouseEvent) {
		// A press for a new tab opens nothing here, nor does one on the job already open.
		const elsewhere = e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey;
		if (!elsewhere && job.id !== view.job) toShow = { id: job.id, top: rowTop(job.id) };
	}
	$effect(() => {
		// Read first: with a job already open, only this one tells the next has taken its place.
		const jobId = view.job;
		if (!side || toShow === null || jobId !== toShow.id) return;
		const { id, top } = toShow;
		toShow = null;
		keepRow(id, top);
		const at = side.getBoundingClientRect().top;
		if (at >= 0 && at < window.innerHeight - 200) return;
		side.focus({ preventScroll: true });
		side.scrollIntoView({ block: 'start' });
	});

	/** Close the open job; the focus goes back to its row. */
	async function closeDetail() {
		const jobId = view.job;
		const top = jobId === null ? null : rowTop(jobId);
		await go({ job: null });
		await tick();
		if (jobId === null) return;
		keepRow(jobId, top);
		if (document.activeElement === document.body) rowLink(jobId)?.focus();
	}

	const stopping = $derived.by(() => {
		const counts = cancelling && (parents[cancelling.id] ?? cancelling).children;
		return counts ? counts.queued + counts.running : 0;
	});

	function toggle(job: Job) {
		if (open.has(job.id)) {
			open.delete(job.id);
			return;
		}
		open.add(job.id);
		if (!children[job.id]) void readChildren(job.id);
	}

	function chooseState(next: 'all' | 'active' | 'failed') {
		void go({ states: next === 'all' ? [] : [...STATE_CHIP_STATES[next]], page: 1 });
	}

	function chooseType(next: 'runs' | 'maintenance') {
		void go({ type: view.type === next ? null : next, kinds: [], page: 1 });
	}

	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	function onSearch(value: string) {
		search = value;
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => void go({ q: value, page: 1 }), 300);
	}
</script>

<svelte:head>
	<title>Activity · Marquee</title>
</svelte:head>

<h1 class="sr-only">Activity</h1>

<div class="top">
	<StatusPanel
		info={workerInfo}
		{unreachable}
		batches={parents}
		{typical}
		{now}
		{busy}
		onOpen={opening}
		onRetry={(job) => void act('retry', job)}
		onDismiss={(job) => void act('dismiss', job)}
	>
		{#if schedules}<UpNext {schedules} {now} />{/if}
	</StatusPanel>
	{#if summary}<ActivityTiles {summary} />{/if}
</div>

<Toolbar>
	<div class="filters">
		<div class="chips" role="group" aria-label="State">
			<Chip
				on={chip === 'all'}
				count={summary?.chips.total ?? null}
				onclick={() => chooseState('all')}
				testid="chip-all">All</Chip
			>
			<Chip
				on={chip === 'active'}
				count={summary?.chips.active ?? null}
				onclick={() => chooseState('active')}
				testid="chip-active">Unfinished</Chip
			>
			<Chip
				on={chip === 'failed'}
				count={summary?.chips.failed ?? null}
				onclick={() => chooseState('failed')}
				testid="chip-failed">Failed</Chip
			>
		</div>
		<div class="chips" role="group" aria-label="Type">
			<Chip on={view.type === 'runs'} onclick={() => chooseType('runs')} testid="chip-runs"
				>Runs</Chip
			>
			<Chip
				on={view.type === 'maintenance'}
				onclick={() => chooseType('maintenance')}
				testid="chip-maintenance">Maintenance</Chip
			>
		</div>
		<div class="search">
			<SearchField
				label="Search movies"
				value={search}
				oninput={(e) => onSearch(e.currentTarget.value)}
				data-testid="job-search"
			/>
		</div>
	</div>
</Toolbar>

<div class="layout" class:with-detail={view.job !== null}>
	<div class="list">
		{#if listError && jobs.length === 0}
			<Notice
				tone="bad"
				message="Failed to load: {listError}"
				onRetry={() => void readList()}
				testid="list-error"
			/>
		{:else if total === null}
			<Notice tone="loading" message="Loading…" />
		{:else}
			{#if listError}<Notice
					tone="bad"
					message="Failed to refresh: {listError}"
					testid="list-error"
				/>{/if}
			{#if total === 0}
				<Notice message={filtered ? 'No matches' : 'No jobs'} testid="no-jobs" />
			{:else}
				<JobTable
					{groups}
					{open}
					{children}
					{parents}
					{typical}
					selected={view.job}
					{now}
					{busy}
					{hrefFor}
					onOpen={opening}
					onToggle={toggle}
					onMore={(job) => void readChildren(job.id, 'more')}
					onDismiss={(job) => void act('dismiss', job)}
				/>
				{#if pages > 1}
					<nav class="pager" aria-label="Pages">
						<Button disabled={view.page <= 1} onclick={() => void go({ page: view.page - 1 })}
							>Newer</Button
						>
						<span>Page {view.page} of {pages}</span>
						<Button disabled={view.page >= pages} onclick={() => void go({ page: view.page + 1 })}
							>Older</Button
						>
					</nav>
				{/if}
			{/if}
		{/if}
	</div>
	{#if view.job !== null}
		<!-- It takes the focus when it opens out of sight, or when its pressed button is gone. -->
		<div class="side" bind:this={side} tabindex="-1" role="region" aria-label="Job {view.job}">
			{#if detail}
				{@const job = detail}
				<JobDetail
					{job}
					{events}
					{eventsError}
					busy={busy[job.id] ?? null}
					{now}
					onAction={(action) => void act(action, job)}
					onClose={() => void closeDetail()}
				/>
			{:else if detailError}
				<Notice tone="bad" message="Failed to load: {detailError}" testid="job-detail-error">
					{#snippet action()}<Button size="sm" onclick={() => void closeDetail()}>Close</Button
						>{/snippet}
				</Notice>
			{:else}
				<Notice tone="loading" message="Loading…" />
			{/if}
		</div>
	{/if}
</div>

<ConfirmDialog
	open={cancelling !== null}
	title="Cancel batch?"
	message="Jobs to cancel: {stopping}"
	confirmLabel="Cancel batch"
	cancelLabel="Keep batch"
	tone="bad"
	busy={cancelling !== null && busy[cancelling.id] !== undefined}
	confirmDisabled={stopping === 0}
	onConfirm={() => cancelling && void act('cancel', cancelling)}
	onCancel={() => (cancelling = null)}
/>

<style>
	.top {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
		margin-bottom: var(--space-16);
	}
	.filters {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8) var(--space-16);
		min-width: 0;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-8);
	}
	.search {
		width: min(100%, 240px);
		margin-left: auto;
	}
	.layout {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-16);
		margin-top: var(--space-12);
	}
	.layout.with-detail {
		grid-template-columns: minmax(0, 1fr) minmax(0, 380px);
	}
	.list {
		min-width: 0;
	}
	/* Beside the list the open job stays in sight, and scrolls by itself when it is taller
	   than the window. */
	.side {
		align-self: start;
		position: sticky;
		top: calc(var(--header-h) + var(--space-12));
		max-height: calc(100dvh - var(--header-h) - var(--space-24));
		overflow-y: auto;
		border-radius: var(--radius);
		scroll-margin-top: calc(var(--header-h) + var(--space-12));
	}
	.side:focus {
		outline: none;
	}
	.pager {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-12);
		margin-top: var(--space-16);
		font-size: var(--fs-control);
		color: var(--muted);
	}
	@media (max-width: 1000px) {
		.layout.with-detail {
			grid-template-columns: minmax(0, 1fr);
		}
		.side {
			position: static;
			order: -1;
			max-height: none;
			overflow: visible;
		}
	}
	@media (max-width: 480px) {
		.search {
			width: 100%;
			margin-left: 0;
		}
	}
</style>
