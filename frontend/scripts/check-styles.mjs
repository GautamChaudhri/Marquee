/** `npm run lint`: fails when a page writes out a size, a corner, or a colour that a token in
 *  `src/app.css` gives, or a control that a component in `src/lib/ui/` gives. What has a reason
 *  to stand is allowed below, piece by piece: one more in the same file still fails, and so
 *  does an entry nothing needs any more. */
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { problemsIn } from './style-drift.mjs';

/** @type {Record<string, string[]>} */
const ALLOWED = {
	// The sign: its letters scale with the page, and its own corners fit the frame of bulbs.
	'src/lib/features/setup/MarqueeSign.svelte': [
		'border-radius: 16px',
		'border-radius: 13px',
		'font-size: clamp(36px, 8.5vw, 62px)',
		'font-size: 26px',
		'font-size: 17px',
		'font-size: 14px'
	],
	// The lightbox: 44 px touch targets over a picture (close, previous, next).
	'src/lib/features/review/Lightbox.svelte': ['height: 44px', '<button>', '<button>', '<button>'],

	// A poster that is pressed as a whole. The picture is the button, so no button's look fits.
	'src/lib/features/library/MovieTile.svelte': ['<button>'],
	'src/lib/features/review/DesignDialog.svelte': ['<button>'],
	'src/lib/features/review/RejectedSections.svelte': ['<button>'],
	'src/lib/features/review/ReviewCard.svelte': ['<button>'],
	'src/lib/features/runs/CandidateGrid.svelte': ['<button>'],
	'src/lib/features/taste/PosterTile.svelte': ['<button>'],
	// The nearest posters: a thumbnail, a title, and a figure in one row.
	'src/lib/features/taste/map/MapDetail.svelte': ['<button>'],

	// The map's legend: a chip's shape, never gold, since each entry shows a colour of the data.
	'src/lib/features/taste/map/MapLegend.svelte': ['<button>'],
	// The app's only sliders, one a ranking weight, with a tick at the default.
	'src/lib/features/settings/EngineTab.svelte': ['<input>'],
	// An event's name opens its preview; the fill behind it takes in the switch beside it.
	'src/lib/features/settings/NotificationsTab.svelte': ['<button>'],

	// The dense job table: one height for every row, and the poster in it.
	'src/lib/features/jobs/JobTable.svelte': ['height: 46px', 'height: 33px'],
	// The least height of the 14-day chart's bars.
	'src/lib/features/jobs/ActivityTiles.svelte': ['min-height: 36px'],
	// Taste: the page's one headline figure, and the room of a two-line label beside a
	// one-line one.
	'src/routes/taste/+page.svelte': ['font-size: 44px', 'min-height: 34px']
};

const root = path.join(import.meta.dirname, '..');
const files = readdirSync(path.join(root, 'src'), { recursive: true, encoding: 'utf8' })
	.map((entry) => `src/${entry.split(path.sep).join('/')}`)
	.filter((file) => /\.(svelte|css)$/.test(file) && file !== 'src/app.css')
	.sort();
const problems = problemsIn(
	new Map(files.map((file) => [file, readFileSync(path.join(root, file), 'utf8')])),
	ALLOWED
);
if (problems.length > 0) {
	for (const problem of problems) console.error(problem);
	console.error('What has a reason to stand goes into the list in scripts/check-styles.mjs.');
	process.exit(1);
}
