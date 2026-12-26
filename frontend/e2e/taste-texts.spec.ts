import type { Page } from '@playwright/test';
import { answers } from './checks';
import { expect, test } from './fixtures';
import { failNext, resetBackend, signIn } from './helpers';

// What Taste, the taste map, and a blind evaluation say in the states the other specs do not
// come to. Where the fake backend never answers that way, its answer is changed on the way to
// the page.

const REFUSED = 'The fake failed this request on purpose';

async function start(page: Page, options: Parameters<typeof resetBackend>[0] = {}) {
	await resetBackend(options);
	await signIn(page);
}

/** Read an "i" beside a heading. */
async function tip(page: Page, name: string) {
	const button = page.getByRole('button', { name, exact: true });
	await button.focus();
	return page.getByRole('tooltip');
}

test('the figures say how they changed, and by how many points', async ({ page }) => {
	await start(page, { evaluations: 'finished' });
	let now = 3;
	await answers(page, '**/api/taste', (body) => {
		Object.assign(body.evaluation.latest.summary.seed, { evaluated: 4, same_design: now });
		Object.assign(body.evaluation.previous.summary.seed, { evaluated: 4, same_design: 2 });
	});
	await page.goto('/taste');
	await expect(page.getByTestId('figure-change')).toHaveText('+25 points since evaluation 1');
	now = 1;
	await page.reload();
	await expect(page.getByTestId('figure-change')).toHaveText('−25 points since evaluation 1');
});

test('the placement popup: what it measures, every outcome, and each reason', async ({ page }) => {
	await start(page, { evaluations: 'finished' });
	await answers(page, '**/api/taste', (body) => {
		Object.assign(body.evaluation.latest.summary.seed, {
			evaluated: 7,
			ranked: 4,
			same_design: 1,
			top3: 2,
			top5: 3,
			gated: 1,
			not_offered: 1,
			failed: 1,
			gated_by: {
				// Two codes with one label are one row.
				'dedup: dedup_sha256': 3,
				'dedup: dedup_phash': 1,
				'ocr: missing_required': 3,
				'ocr: ocr_rejected': 2,
				'ocr: ?': 1
			}
		});
	});
	await page.goto('/taste');
	await expect(page.getByTestId('outcome-legend').locator('li')).toHaveText([
		'Top pick: 1',
		'Designs 2–3: 1',
		'Designs 4–5: 1',
		'Designs 6+: 1',
		'Rejected: 1',
		'Not offered: 1',
		'Failed: 1'
	]);
	await page.getByTestId('evaluation-card').getByRole('button', { name: 'Details' }).click();
	const popup = page.getByTestId('evaluation-dialog');
	await expect(popup.getByText('Rejection reasons', { exact: true })).toBeVisible();
	await expect(popup.getByTestId('evaluation-gates').locator('li')).toHaveText([
		/^Duplicate\s*4$/,
		/^Required text missing\s*3$/,
		/^Text check\s*2$/,
		/^Reason not recorded\s*1$/
	]);
	await expect(popup.getByRole('heading', { name: 'Trend', exact: true })).toBeVisible();
	await expect(await tip(page, 'About comparing evaluations')).toHaveText(
		'Evaluations are comparable only with the same profile and settings.'
	);
	await popup.getByTestId('head-tip').getByRole('button').focus();
	await expect(page.getByRole('tooltip')).toHaveText(
		'Each movie is run again without its own poster in the profile. Placement is the rank your poster received. Library files are not changed.'
	);
});

test('the agreement popup: what it counts, by month, by profile, and apart', async ({ page }) => {
	await start(page);
	const tally = { reviewed: 4, agreed: 3, top3: 4, percent: 75 };
	await answers(page, '**/api/taste', (body) => {
		body.agreement = {
			blind: tally,
			not_blind: { ...tally, reviewed: 2, agreed: 1 },
			unknown: { ...tally, reviewed: 5, agreed: 0 },
			by_month: { '2026-11': tally, '2026-12': tally },
			by_profile: { '2': tally }
		};
	});
	await page.goto('/taste');
	const tile = page.getByTestId('card-reviews');
	await expect(tile).toContainText('of 4 blind reviews');
	await tile.click();
	const popup = page.getByTestId('reviews-dialog');
	await expect(popup.getByRole('heading', { level: 2 })).toHaveText('Top pick agreement');
	await expect(popup.getByTestId('agreement-apart').locator('li')).toHaveText([
		'Not blind · Top pick kept: 1 of 2',
		'Blind status unknown · Top pick kept: 0 of 5'
	]);
	const months = popup.getByTestId('agreement-by-month');
	await expect(months.getByRole('columnheader')).toHaveText([
		'Month',
		'Reviews',
		'Top pick kept',
		'First 3 designs'
	]);
	await expect(months.getByRole('rowheader')).toHaveText(['Dec 2026', 'Nov 2026']);
	// By profile stands open, under its own heading.
	await expect(popup.getByRole('heading', { name: 'By profile', exact: true })).toBeVisible();
	await expect(popup.getByTestId('agreement-by-profile').getByRole('rowheader')).toHaveText('2');
	await popup.getByTestId('head-tip').getByRole('button').focus();
	await expect(page.getByRole('tooltip')).toHaveText(
		'Blind runs only. In a blind run, the movie has no liked poster in the profile.'
	);
});

test('the correction when it is off, and what it is', async ({ page }) => {
	await start(page);
	await answers(page, '**/api/taste', (body) =>
		Object.assign(body.residual, { scorer: 'weighted', in_use: false })
	);
	await page.goto('/taste');
	await expect(page.getByTestId('card-learning')).toContainText('Off');
	await page.getByTestId('card-learning').click();
	const popup = page.getByTestId('learning-dialog');
	await expect(popup.getByRole('link', { name: 'View in Settings' })).toHaveAttribute(
		'href',
		'/settings?tab=engine'
	);
	await popup.getByTestId('head-tip').getByRole('button').focus();
	await expect(page.getByRole('tooltip')).toHaveText(
		'Score correction learned from your answers. In use only when it improves accuracy on held-out movies.'
	);
});

test('the profile counts disliked posters when there are any', async ({ page }) => {
	await start(page);
	await answers(page, '**/api/taste', (body) => {
		body.profile.positives = 59;
		body.profile.negatives = 3;
	});
	await page.goto('/taste');
	await page.getByTestId('taste-status').getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('profile')).toContainText(/Posters\s*Liked: 59 · Disliked: 3/);
});

test('what each answer did, and what it changed', async ({ page }) => {
	await start(page);
	await page.goto('/review/12');
	await page.getByTestId('use-poster').click();
	await page.getByRole('dialog').getByRole('button', { name: 'Use this poster' }).click();
	await expect(page.getByTestId('answer-result')).toBeVisible();
	await answers(page, '**/api/feedback?*', (body) => {
		const base = { ...body.items[0], revoked_by: null, revokes_event_id: null, run_id: null };
		const row = (id: number, values: object) => ({ ...base, id, movie_id: id, ...values });
		body.items = [
			row(101, { action: 'rank', context: { order: [1, 2, 3], hated: [4, 5] } }),
			row(102, { action: 'reject', context: {} }),
			row(103, { action: 'remove', context: { polarity: 'positive' } }),
			row(104, { action: 'remove', context: { polarity: 'negative' } }),
			row(105, { action: 'override', context: {} })
		];
		body.total = 5;
	});
	await answers(page, '**/api/taste/exemplars?*movie_ids*', (body) => {
		const row = (movie: number, values: object) => ({
			id: movie * 10,
			movie_id: movie,
			polarity: 'positive',
			source: 'feedback',
			state: 'active',
			event_id: null,
			ended_by_event_id: null,
			...values
		});
		body.items = [
			row(101, { event_id: 101, polarity: 'negative' }),
			row(105, { event_id: 105 }),
			row(105, { id: 1051, event_id: 90, state: 'superseded', ended_by_event_id: 105 })
		];
	});
	await page.goto('/taste');
	const rows = page.getByTestId('recent-feedback').getByTestId('answer');
	await expect(rows).toHaveCount(5);
	await expect(rows.nth(0)).toContainText('Ranked: 3 designs');
	await expect(rows.nth(0).getByTestId('answer-changes')).toHaveText('Disliked added: 1');
	await expect(rows.nth(1)).toContainText('All designs disliked');
	await expect(rows.nth(2)).toContainText('Training poster removed');
	await expect(rows.nth(3)).toContainText('Disliked training poster removed');
	await expect(rows.nth(4)).toContainText('Other poster chosen');
	await expect(rows.nth(4).getByTestId('answer-changes')).toHaveText(
		"Replaced earlier answer's poster"
	);
	await page.getByRole('button', { name: 'All answers: 5' }).click();
	const first = page.getByTestId('answers-dialog').getByTestId('answer').first();
	await expect(first).toContainText('Disliked: 2');
});

test('training posters that were undone, and a list with none', async ({ page }) => {
	await start(page);
	await answers(page, '**/api/taste', (body) => {
		body.exemplars.revoked = { positive: 1, negative: 0 };
	});
	let none = false;
	await answers(page, '**/api/taste/exemplars?*', (body) => {
		if (none) Object.assign(body, { items: [], total: 0 });
		else if (body.items[0])
			Object.assign(body.items[0], { state: 'revoked', ended_by_event_id: 7 });
	});
	await page.goto('/taste');
	await page.getByRole('button', { name: /^All training/ }).click();
	const popup = page.getByTestId('posters-dialog');
	await expect(popup.getByTestId('chip-revoked')).toHaveText(/^Undone\s*1$/);
	const tile = popup.getByTestId('exemplar').first();
	await expect(tile).toHaveAccessibleName('Heat, undone');
	await tile.click();
	await expect(popup.getByTestId('poster-status')).toHaveText('Undone by answer 7');
	await expect(popup.getByTestId('poster-facts')).toHaveText(
		/^\s*Learned from\s*Library\s*Status\s*Undone by answer 7\s*$/
	);
	none = true;
	await page.reload();
	await expect(page.getByTestId('posters-section')).toContainText('No training posters');
	await page.goto('/taste/map');
	await page.locator('main').getByRole('link', { name: 'Taste' }).click();
	await expect(page.getByTestId('posters-section')).toContainText('No training posters');
});

test('a removal sent twice is recorded once, and an undo that fails says so', async ({ page }) => {
	await start(page);
	await page.route('**/api/taste/exemplars/1/remove', async (route) => {
		const response = await route.fetch();
		await route.fulfill({ response, status: 200 });
	});
	await page.goto('/taste');
	await page.getByRole('button', { name: /^All training/ }).click();
	const popup = page.getByTestId('posters-dialog');
	await popup.getByTestId('exemplar').first().click();
	await popup.getByTestId('stop-learning').click();
	await page
		.getByRole('dialog', { name: 'Remove Heat from training posters?' })
		.getByRole('button', { name: 'Remove from training' })
		.click();
	await expect(popup.getByTestId('removed-result')).toContainText('Already recorded: Answer 1');
	await page.keyboard.press('Escape');
	await failNext('/api/feedback/1/revoke', 409);
	const section = page.getByTestId('answers-section');
	await section.getByRole('button', { name: 'Undo' }).click();
	await expect(section.getByRole('alert')).toHaveText(`Not undone: ${REFUSED}`);
});

test('a rebuild that fails with no reason, and a build that does', async ({ page }) => {
	await start(page, { hold: true });
	await page.route(/\/api\/jobs\/\d+$/, async (route) => {
		const response = await route.fetch();
		const json = { ...(await response.json()), state: 'failed', error: null };
		await route.fulfill({ response, json });
	});
	await page.goto('/taste');
	await page.getByRole('button', { name: 'Rebuild profile' }).click();
	await expect(page.getByTestId('rebuild-note')).toHaveText('Not rebuilt: Reason not recorded');
	await expect(page.locator('.toast').first()).toContainText(/^Taste rebuild: Failed.* · Job \d+/);

	await resetBackend({ profile: 'none', hold: true });
	await page.goto('/taste');
	await page.getByTestId('hand-picked').getByText('Yes', { exact: true }).click();
	await page.getByTestId('first-profile-build').click();
	await expect(page.getByTestId('first-profile-reason')).toContainText(
		'Not built: Reason not recorded'
	);
});

test('the map: its name, a disliked match, and a color with nothing to show', async ({ page }) => {
	await start(page);
	await answers(page, '**/api/taste/map', (body) => {
		body.groups = [];
		for (const p of body.points) Object.assign(p, { group: null, landing: null });
		Object.assign(body.points[0], { liked: false, title: 'Poster 0000', year: 1950 });
		Object.assign(body.points[1], { source: 'feedback', event_id: 3, year: null });
		body.fallback = 'no memory';
		body.method = 'pca';
		body.current = false;
		body.evaluation = null;
	});
	await page.goto('/taste/map');
	await expect(
		page.getByRole('application').or(page.locator('canvas[aria-label]')).first()
	).toHaveAccessibleName(
		'Taste map · Posters: 60. Drag or arrow keys: move or turn. Scroll, plus, or minus: zoom. 0: reset. Escape: clear selection.'
	);
	const select = page.getByLabel('Color by');
	await expect(select.locator('option')).toHaveText([
		'Genre',
		'Placement · blind evaluation (none completed)',
		'Decade',
		'Group · cluster (minimum posters: 12)',
		'Learned from',
		'Darkness',
		'Colorfulness',
		'Aesthetic',
		'Faces · face count'
	]);
	const legend = page.getByTestId('map-legend');
	await expect(legend).toContainText('No value');
	await expect(legend).not.toContainText('Hollow');
	await expect(page.getByTestId('legend-label').filter({ hasText: 'Other genres' })).toHaveText(
		/^Other genres \(\d+\): \d+$/
	);
	await select.selectOption('source');
	await expect(legend).toContainText('Library, answer, or disliked');
	await expect(page.getByTestId('legend-label')).toHaveText([
		/^Library: \d+$/,
		/^Answer: \d+$/,
		/^Disliked: \d+$/
	]);

	const field = page.getByTestId('find-poster');
	await expect(field).toHaveAttribute('placeholder', 'Search by title');
	await field.fill('Poster 0000');
	await expect(page.getByTestId('find-match')).toHaveText('Poster 0000 (1950) · Disliked');
	await field.fill('Poster 0001');
	await field.press('Enter');
	const panel = page.getByTestId('map-detail');
	await expect(panel).toContainText('Year: Unknown · ');
	await expect(page.getByTestId('detail-sentence')).toHaveText(
		'Liked · Learned from: Answer 3 · In use'
	);
	await expect(page.getByTestId('detail-group')).toHaveText('None');
	await expect(panel).toContainText(/Placement\s*blind evaluation\s*Not evaluated/);

	await page.getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('map-details')).toHaveText(
		/^\s*Projection\s*PCA · UMAP failed: no memory\s*Taste profile\s*4 \(not in use\)\s*Built.+Blind evaluation\s*None\s*$/s
	);
	await page.keyboard.press('Escape');

	await page.getByRole('button', { name: '3D' }).click();
	const rotation = page.getByTestId('sway-switch');
	await expect(rotation).toHaveAttribute('title', 'Slow rotation while idle');
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await expect(rotation).toHaveAttribute('title', 'Disabled by system reduced-motion setting');
});

test('the map’s captions for placement and groups', async ({ page }) => {
	await start(page);
	await page.goto('/taste/map');
	const legend = page.getByTestId('map-legend');
	await page.getByLabel('Color by').selectOption('landing');
	await expect(legend).toContainText('Placement in the latest blind evaluation');
	await expect(legend).toContainText('Designs 6+');
	await page.getByLabel('Color by').selectOption('group');
	await expect(legend).toContainText('Similarity groups, named by genre');
	// More groups than there are colors: the smallest share one entry.
	await answers(page, '**/api/taste/map', (body) => {
		body.groups = Array.from({ length: 10 }, (_, id) => ({ id, name: `Group ${id}`, size: 6 }));
		body.points.forEach((p: { group: number }, i: number) => (p.group = i % 10));
	});
	await page.reload();
	await page.getByLabel('Color by').selectOption('group');
	await expect(page.getByTestId('legend-label').last()).toHaveText(/^Other groups \(\d+\): \d+$/);
});

test('a map of a profile that is gone, and one whose last rebuild failed', async ({ page }) => {
	await start(page, { map: 'stale_failed' });
	await answers(page, '**/api/taste/map', (body) => {
		body.current = true;
		body.profile_id = null;
		body.job.error = null;
	});
	await page.goto('/taste/map');
	await expect(page.getByTestId('map-job-failed')).toHaveText('Not rebuilt: Reason not recorded');
	await page.getByRole('button', { name: 'Details' }).click();
	await expect(page.getByTestId('map-details')).toContainText('Previous profile');
});

test('the map’s card says what is missing', async ({ page }) => {
	await start(page, { map: 'too_few' });
	await page.goto('/taste');
	const line = page.getByTestId('taste-map-line');
	await expect(line).toHaveText('Minimum training posters: 5');
	await resetBackend({ map: 'no_profile' });
	await page.reload();
	await expect(line).toHaveText('Taste profile: Not built');
});

test('a blind evaluation: one that is unknown, one that fails, and its badges', async ({
	page
}) => {
	await start(page, { evaluations: 'finished' });
	await page.goto('/taste/evaluations/99');
	await expect(page.getByRole('alert')).toHaveText('Blind evaluation not found');
	await answers(page, /\/api\/taste\/evaluations\/2$/, (body) => {
		if (body.detail) return;
		body.state = 'failed';
		body.summary.all.failed = 2;
	});
	await answers(page, '**/api/taste/evaluations/2/results*', (body) => {
		Object.assign(body.items[0], { stage: null, reason: null });
		Object.assign(body.items[1], { pick_is_match: false });
	});
	await failNext('/api/taste/evaluations/2', 503, 'GET');
	await page.goto('/taste/evaluations/2');
	const failed = page.getByRole('alert');
	await expect(failed).toContainText('Failed to load: ');
	await failed.getByRole('button', { name: 'Try again' }).click();
	await expect(page.getByTestId('evaluation-summary')).toContainText('Failed runs: 2 of 4');
	const badges = page.getByTestId('outcome-badge');
	await expect(badges.nth(0)).toHaveText('Reason not recorded');
	await expect(badges.nth(1)).toHaveText('Top pick · Other variant');
	await answers(page, '**/api/taste/evaluations/2/results*', (body) =>
		Object.assign(body, { items: [], total: 0 })
	);
	await page.reload();
	await expect(page.getByText('No results', { exact: true })).toBeVisible();
});
