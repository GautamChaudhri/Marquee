/** Finds sizes and corners written out by hand where a token from `src/app.css` belongs: a
 *  literal `font-size`, `border-radius`, or control height, in a component's <style> or in a
 *  .css file other than app.css. `check-styles.mjs` runs it for `npm run lint`. */

/** Heights from 24 to 48 px are taken for a control's; a dot is smaller and a picture larger. */
const CONTROL_HEIGHT = { min: 24, max: 48 };

/** Whether a value has a length written out: `13px`, `50%`, `0 0 7px 7px`, `clamp(…)`.
 * @param {string} value */
function isLiteral(value) {
	// What a token gives, and arithmetic on it, is not a literal of its own.
	const bare = value.replace(/calc\([^;]*var\(--[^;]*\)/g, '').replace(/var\(--[\w-]+\)/g, '');
	return /(^|[\s(,])\d*\.?\d+(px|r?em|%|pt|ch|v[hw])/.test(bare);
}

/** The CSS of a file: a component's <style> blocks, or a stylesheet whole.
 * @param {string} file
 * @param {string} text */
export function cssOf(file, text) {
	if (!file.endsWith('.svelte')) return text;
	return [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n');
}

/** Every literal found in one file's CSS, as `property: value`.
 * @param {string} css */
export function literalsIn(css) {
	const plain = css.replace(/\/\*[\s\S]*?\*\//g, '');
	const found = [];
	const property =
		/(?<![\w-])(font-size|border(?:-(?:top|bottom)-(?:left|right))?-radius|(?:min-)?height)\s*:\s*([^;{}]+)/g;
	for (const [, name, raw] of plain.matchAll(property)) {
		const value = raw.trim();
		if (name.endsWith('height')) {
			const px = /^(\d*\.?\d+)px$/.exec(value);
			if (!px) continue;
			const size = Number(px[1]);
			if (size < CONTROL_HEIGHT.min || size > CONTROL_HEIGHT.max) continue;
		} else if (!isLiteral(value)) continue;
		found.push(`${name}: ${value}`);
	}
	return found;
}

/** Compare today's count per file with the recorded one. `over` has more than recorded and
 *  fails; `under` has fewer, and the record must follow it down.
 * @param {Record<string, number>} counts
 * @param {Record<string, number>} baseline */
export function compare(counts, baseline) {
	const files = [...new Set([...Object.keys(counts), ...Object.keys(baseline)])].sort();
	const rows = files.map((file) => ({
		file,
		now: counts[file] ?? 0,
		recorded: baseline[file] ?? 0
	}));
	return {
		over: rows.filter((row) => row.now > row.recorded),
		under: rows.filter((row) => row.now < row.recorded)
	};
}
