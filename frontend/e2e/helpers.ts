import { expect, type Locator, type Page } from '@playwright/test';
import { E2E_API_KEY, E2E_PASSWORD, E2E_USERNAME, FAKE_URL } from '../playwright.config';

/** Start the fake backend afresh. `review: 'none'` leaves no run waiting for a review;
 *  `problems` makes the system summary report a schema behind and a missing model;
 *  `evaluations` gives two finished blind evaluations, or those and one running, or those and
 *  a newer cancelled and a newer failed one (`stopped`); `residual: 'active'` gives an active
 *  residual, and `'refused'` a last training that changed nothing; `production` makes the
 *  system summary the container's (container paths); `deployedBy: 'owner'` makes Alien's
 *  poster, which the deploy policy wrote, the owner's choice instead; `maintenance` adds a
 *  finished database backup job and a finished retention job; `hold` keeps every job the
 *  fake makes where it starts until `releaseJobs()`, so a test can look at a running job
 *  without racing the fake's clock. `map` sets the taste map's state (`ready` by default;
 *  `stale` is an older map with a build running, `stale_failed` one whose new build failed,
 *  `stale_idle` one with no build queued, `running` and `failed` no map with a build running
 *  or failed), `mapPoints` how many made-up points it has (60 by default), and `minLiked`
 *  how many liked posters a removal must leave (1 by default) and a first taste profile needs
 *  (30 by default), `noPoster` that Film 05 has
 *  no poster in its folder, `oldReader` that run evidence comes from the older reader
 *  (nothing drawable), and `needsPoster` how many films from Film 40 on lose their posters
 *  (with no run, each needs one), `noYear` that Film 06 has no year, and `connections` the
 *  stored connections (`connected` by default; `not_set` has no Radarr, `unreachable` a
 *  Radarr whose last check failed). */
export async function resetBackend(
	options: {
		review?: 'none' | 'many';
		problems?: boolean;
		evaluations?: 'finished' | 'running' | 'stopped';
		residual?: 'active' | 'refused';
		production?: boolean;
		deployedBy?: 'owner';
		maintenance?: boolean;
		hold?: boolean;
		/** No run is queued (by default one of Arrival, its first, waits and never starts). */
		idle?: boolean;
		map?:
			| 'ready'
			| 'stale'
			| 'stale_failed'
			| 'stale_idle'
			| 'none'
			| 'running'
			| 'failed'
			| 'too_few'
			| 'no_profile';
		mapPoints?: number;
		minLiked?: number;
		noPoster?: boolean;
		oldReader?: boolean;
		needsPoster?: number;
		noYear?: boolean;
		connections?: 'connected' | 'not_set' | 'unreachable';
		retentionRefused?: boolean;
		/** No blind evaluation has succeeded: the estimate answers 409. */
		noEvaluation?: boolean;
		/** The newest evaluation ran with other engine values than those in effect. */
		engineUnmeasured?: boolean;
		/** A webhook destination is stored (its address ends in 4f2a). */
		notifyWebhook?: boolean;
		/** The worker as GET /api/worker gives it: `standby` (the default; `running` while a
		 *  job runs), `offline`, or `down` (the route fails). */
		worker?: 'standby' | 'offline' | 'down';
		/** The worker's GPU process: `asleep` by default. */
		gpu?: 'loaded' | 'asleep';
		/** `all` adds a failed health check and an overdue backup to the issues; `none`
		 *  dismisses the failed sync, so nothing is open. */
		issues?: 'all' | 'none';
		/** A "Rerun all" batch of 60 runs: `running` (12 succeeded, one running, the rest
		 *  queued; with `hold` it stays so), or `done` (59 succeeded, one failed). */
		batch?: 'running' | 'done';
		/** No run awaiting review can be re-sorted from its record: each needs a rerun. */
		rerunRequired?: boolean;
		/** The library folders: `found` by default (both saved and found); `missing` (1080p's
		 *  folder gone, 4K missing two movie folders and not writable), `none`, `environment`
		 *  (MOVIE_ROOTS sets them), or `noradarr` (Radarr does not answer). */
		folders?: 'found' | 'missing' | 'none' | 'environment' | 'noradarr';
		/** What the worker found for the Processor setting: `gpu` (a usable GeForce RTX 3070,
		 *  the default), `cpu` (no usable GPU), or `unreported` (no worker has said yet). */
		processorHost?: 'gpu' | 'cpu' | 'unreported';
		/** The saved Processor setting (`auto` by default). */
		processor?: 'auto' | 'nvidia' | 'cpu';
		/** Alien's poster was restored automatically (`action: 'recover'`) from a Mediux pick. */
		recoveredMediux?: boolean;
		/** How far setup has come: `complete` by default; `fresh` (no account), `incomplete`
		 *  (the account only), or `updated` (set up before accounts existed: no account). */
		setup?: 'complete' | 'fresh' | 'incomplete' | 'updated';
		/** Only the films up to this number have a poster; 0: none has, so a seed has nothing to
		 *  read. */
		posters?: number;
		/** No taste profile: `none` (nothing learned from yet), or `lost` (its posters are kept). */
		profile?: 'none' | 'lost';
		/** Only the films up to this number: a library too small for a first profile. */
		movies?: number;
		/** A rebuild ends well with nothing built: too few liked posters. */
		rebuildSkipped?: boolean;
		/** The Welcome page's system check: all passing, or `problems` (the worker not
		 *  running, model files missing, processor unknown, library folders not set). */
		checks?: 'passing' | 'problems';
		/** Runs are unranked: Film 09's run 18 awaits a choice (nine posters, six designs), and
		 *  Film 10's poster was chosen from its unranked run 19. */
		unranked?: boolean;
	} = {}
): Promise<void> {
	const params = new URLSearchParams();
	if (options.review) params.set('review', options.review);
	if (options.problems) params.set('problems', '1');
	if (options.production) params.set('production', '1');
	if (options.deployedBy) params.set('deployedBy', options.deployedBy);
	if (options.maintenance) params.set('maintenance', '1');
	if (options.hold) params.set('hold', '1');
	if (options.idle) params.set('idle', '1');
	if (options.rerunRequired) params.set('rerunRequired', '1');
	if (options.evaluations) params.set('evaluations', options.evaluations);
	if (options.residual) params.set('residual', options.residual);
	if (options.map) params.set('map', options.map);
	if (options.mapPoints) params.set('mapPoints', String(options.mapPoints));
	if (options.minLiked) params.set('minLiked', String(options.minLiked));
	if (options.noPoster) params.set('noPoster', '1');
	if (options.oldReader) params.set('oldReader', '1');
	if (options.noYear) params.set('noYear', '1');
	if (options.needsPoster) params.set('needsPoster', String(options.needsPoster));
	if (options.connections) params.set('connections', options.connections);
	if (options.retentionRefused) params.set('retentionRefused', '1');
	if (options.noEvaluation) params.set('noEvaluation', '1');
	if (options.engineUnmeasured) params.set('engineUnmeasured', '1');
	if (options.notifyWebhook) params.set('notifyWebhook', '1');
	if (options.worker) params.set('worker', options.worker);
	if (options.gpu) params.set('gpu', options.gpu);
	if (options.issues) params.set('issues', options.issues);
	if (options.batch) params.set('batch', options.batch);
	if (options.folders) params.set('folders', options.folders);
	if (options.recoveredMediux) params.set('recoveredMediux', '1');
	if (options.processorHost) params.set('processorHost', options.processorHost);
	if (options.processor) params.set('processor', options.processor);
	if (options.setup) params.set('setup', options.setup);
	if (options.profile) params.set('profile', options.profile);
	if (options.rebuildSkipped) params.set('rebuildSkipped', '1');
	if (options.posters !== undefined) params.set('posters', String(options.posters));
	if (options.movies) params.set('movies', String(options.movies));
	if (options.checks) params.set('checks', options.checks);
	if (options.unranked) params.set('unranked', '1');
	const response = await fetch(`${FAKE_URL}/__fake/reset?${params}`, { method: 'POST' });
	expect(response.ok).toBe(true);
}

/** What the fake's next test, save, or check of a connection finds. */
export async function connectionOutcome(
	status: 'connected' | 'key_refused' | 'unreachable' | 'error'
): Promise<void> {
	const response = await fetch(`${FAKE_URL}/__fake/connection-outcome?status=${status}`, {
		method: 'POST'
	});
	expect(response.ok).toBe(true);
}

/** Every answer the fake's connection routes sent for `path`, as text, oldest first. */
export async function answeredBodies(path: string): Promise<string[]> {
	return (await fetch(`${FAKE_URL}/__fake/answered?path=${encodeURIComponent(path)}`)).json();
}

/** Queue runs of these movies past the page, as another tab or a sync would. */
export async function queueRuns(movieIds: number[]): Promise<void> {
	const answer = await fetch(`${FAKE_URL}/api/runs/batch`, {
		method: 'POST',
		headers: { 'x-api-key': E2E_API_KEY, 'content-type': 'application/json' },
		body: JSON.stringify({ movie_ids: movieIds })
	});
	if (answer.status !== 202) throw new Error(`queueing runs answered ${answer.status}`);
}

/** Keep every job made from now on where it starts, until `releaseJobs()`. */
export async function holdJobs(): Promise<void> {
	const response = await fetch(`${FAKE_URL}/__fake/hold`, { method: 'POST' });
	expect(response.ok).toBe(true);
}

/** Let the jobs `holdJobs()` or `resetBackend({ hold: true })` kept move on by themselves. */
export async function releaseJobs(): Promise<void> {
	const response = await fetch(`${FAKE_URL}/__fake/release`, { method: 'POST' });
	expect(response.ok).toBe(true);
}

/** Every JSON body the fake backend received for `path`, oldest first. */
export async function receivedBodies(path: string): Promise<Record<string, unknown>[]> {
	return (await fetch(`${FAKE_URL}/__fake/received?path=${encodeURIComponent(path)}`)).json();
}

/** Make the fake answer the next `method` request for `path` with `status`, after
 *  receiving it. */
export async function failNext(path: string, status: number, method = 'POST'): Promise<void> {
	const params = new URLSearchParams({ path, status: String(status), method });
	const response = await fetch(`${FAKE_URL}/__fake/fail-next?${params}`, { method: 'POST' });
	expect(response.ok).toBe(true);
}

/** What the fake backend saw on the last request for `path`: whether the key matched and
 *  whether a cookie or an Authorization header came through. Never a value. Empty when the
 *  path was not requested since the last reset. */
export async function lastBackendRequest(path: string): Promise<{
	method?: string;
	path?: string;
	credential?: 'none' | 'key' | 'session' | 'wrong';
	cookie_forwarded?: boolean;
	api_key_header?: boolean;
}> {
	return (await fetch(`${FAKE_URL}/__fake/last?path=${encodeURIComponent(path)}`)).json();
}

export async function signIn(page: Page, next = '/'): Promise<void> {
	await page.goto(next === '/' ? '/signin' : `/signin?next=${encodeURIComponent(next)}`);
	await page.getByLabel('Username').fill(E2E_USERNAME);
	await page.getByLabel('Password').fill(E2E_PASSWORD);
	await page.getByRole('button', { name: 'Sign in' }).click();
	await page.waitForURL((url) => url.pathname === next.split('?')[0]);
}

/** The entries of a text settings popup's list whose names show in full without scrolling it. */
export async function namesInSight(popup: Locator): Promise<string[]> {
	return popup.getByTestId('profile-list').evaluate((list) => {
		const box = list.getBoundingClientRect();
		return [...list.querySelectorAll('button .words')]
			.filter((name) => {
				const { left, right } = name.getBoundingClientRect();
				return left >= box.left && right <= box.right && name.scrollWidth <= name.clientWidth;
			})
			.map((name) => name.textContent!.trim());
	});
}
