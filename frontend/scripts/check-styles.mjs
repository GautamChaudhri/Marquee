/** `npm run lint`: fails when a file has more hand-written sizes or corners than
 *  `style-baseline.json` records for it, or fewer (the record is then too loose). With
 *  `--lower` it writes the lower counts; it never raises one. */
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { compare, cssOf, literalsIn } from './style-drift.mjs';

const root = path.resolve(import.meta.dirname, '..');
const record = path.join(root, 'style-baseline.json');
const lower = process.argv.includes('--lower');

const found = {};
for (const entry of readdirSync(path.join(root, 'src'), { recursive: true })) {
	const file = `src/${entry.split(path.sep).join('/')}`;
	if (!/\.(svelte|css)$/.test(file) || file === 'src/app.css') continue;
	const literals = literalsIn(cssOf(file, readFileSync(path.join(root, file), 'utf8')));
	if (literals.length > 0) found[file] = literals;
}
const counts = Object.fromEntries(
	Object.keys(found)
		.sort()
		.map((file) => [file, found[file].length])
);
const first = !existsSync(record);
const baseline = first ? {} : JSON.parse(readFileSync(record, 'utf8'));
const { over, under } = compare(counts, baseline);

if (lower && (first || over.length === 0)) {
	writeFileSync(record, `${JSON.stringify(counts, null, '\t')}\n`);
	const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
	console.log(`Recorded: ${total} in ${Object.keys(counts).length} files.`);
	process.exit(0);
}
for (const { file, now, recorded } of over) {
	console.error(`${file}: ${now} hand-written sizes or corners, ${recorded} allowed.`);
	for (const literal of found[file]) console.error(`    ${literal}`);
}
if (over.length > 0) {
	console.error('Use a token from src/app.css, or a component from src/lib/ui/.');
	process.exit(1);
}
if (under.length > 0) {
	for (const { file, now, recorded } of under) {
		console.error(`${file}: ${now} hand-written sizes or corners, ${recorded} recorded.`);
	}
	console.error('Fewer than recorded: run `npm run lint:lower` and commit the record.');
	process.exit(1);
}
