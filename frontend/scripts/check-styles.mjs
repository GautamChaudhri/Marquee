/** `npm run lint`: fails when a file has more hand-written sizes, corners, or colours than
 *  `style-baseline.json` records for it, or fewer (the record is then too loose), and when a
 *  page turns off the rule against raw controls. With `--lower` it writes the lower counts; it
 *  never raises one, and never makes up a record that is missing. `--root` checks another
 *  folder (for its tests). */
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { parseArgs } from 'node:util';
import { compare, driftIn, silencersIn } from './style-drift.mjs';

const { values: options } = parseArgs({
	options: { lower: { type: 'boolean', default: false }, root: { type: 'string' } }
});
const root = path.resolve(options.root ?? path.join(import.meta.dirname, '..'));
const record = path.join(root, 'style-baseline.json');

/** @param {string[]} lines
 * @returns {never} */
function fail(...lines) {
	for (const line of lines) console.error(line);
	process.exit(1);
}

if (!existsSync(record)) {
	fail('style-baseline.json is missing: bring it back from git. It is never made anew.');
}

/** @type {Record<string, string[]>} */
const found = {};
const silenced = [];
for (const entry of readdirSync(path.join(root, 'src'), { recursive: true, encoding: 'utf8' })) {
	const file = `src/${entry.split(path.sep).join('/')}`;
	if (!/\.(svelte|css)$/.test(file) || file === 'src/app.css') continue;
	const text = readFileSync(path.join(root, file), 'utf8');
	const literals = driftIn(file, text);
	if (literals.length > 0) found[file] = literals;
	if (file.endsWith('.svelte') && !file.startsWith('src/lib/ui/')) {
		for (const comment of silencersIn(text)) silenced.push(`${file}: ${comment}`);
	}
}
if (silenced.length > 0) {
	fail(...silenced, 'A page may not turn off the rule against raw controls.');
}

const counts = Object.fromEntries(
	Object.keys(found)
		.sort()
		.map((file) => [file, found[file].length])
);
const { over, under } = compare(counts, JSON.parse(readFileSync(record, 'utf8')));
if (over.length > 0) {
	fail(
		...over.flatMap(({ file, now, recorded }) => [
			`${file}: ${now} hand-written sizes, corners, or colours, ${recorded} allowed.`,
			...found[file].map((literal) => `    ${literal}`)
		]),
		'Use a token from src/app.css, or a component from src/lib/ui/.'
	);
}
if (options.lower) {
	writeFileSync(record, `${JSON.stringify(counts, null, '\t')}\n`);
	const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
	console.log(`Recorded: ${total} in ${Object.keys(counts).length} files.`);
} else if (under.length > 0) {
	fail(
		...under.map(
			({ file, now, recorded }) =>
				`${file}: ${now} hand-written sizes, corners, or colours, ${recorded} recorded.`
		),
		'Fewer than recorded: run `npm run lint:lower` and commit the record.'
	);
}
