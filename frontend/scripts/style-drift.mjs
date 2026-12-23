/** Finds what a page writes out by hand where a token from `src/app.css` or a component from
 *  `src/lib/ui/` belongs. `check-styles.mjs` runs it for `npm run lint` over every .svelte and
 *  .css file but app.css, on three places: a stylesheet, a component's <style>, and the inline
 *  styles in its markup (`style="…"`, `style:height=…`). It finds a literal
 *
 *  - font size (`font-size`, or the size in the `font` shorthand), a keyword such as `small`
 *    included;
 *  - corner radius, the logical properties included;
 *  - control height (`height`, `min-height`, `block-size`, `min-block-size`): 24 to 48 px,
 *    since a dot is smaller and a picture larger, and any length added to a control's height;
 *  - colour (hex, `rgb()`, `hsl()`, `oklch()`, and the like), a local custom property's and an
 *    SVG attribute's included.
 *
 *  and a raw control in a page's markup (`<button>`, `<select>`, `<input>`, `<textarea>`).
 *  A size held in a local custom property is not found. */

const CONTROL_HEIGHT = { min: 24, max: 48 };

const LENGTH = /(?<![\w#.-])(\d*\.?\d+)(px|r?em|pt|ch|ex|%|[sld]?v(?:[hwib]|min|max))(?![\w-])/g;
const SIZE_WORD =
	/(?<![\w-])(?:xx-small|x-small|small|medium|large|x-large|xx-large|xxx-large|smaller|larger)(?![\w-])/;
const COLOUR =
	/#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])|(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(\s*(?!from\b)/i;

const FONT_SIZE = /^font(?:-size)?$/;
const RADIUS = /^border-(?:(?:top|bottom)-(?:left|right)-|(?:start|end)-(?:start|end)-)?radius$/;
const HEIGHT = /^(?:min-)?(?:height|block-size)$/;

/** The lengths written out in a value; what a token gives is not one.
 * @param {string} value */
function lengthsIn(value) {
	const bare = value.replace(/var\(\s*--[\w-]+/g, 'var(');
	return [...bare.matchAll(LENGTH)].map((m) => ({ size: Number(m[1]), unit: m[2] }));
}

/** A length in px, at 16 px to the em; null when it depends on something else (%, vh).
 * @param {{ size: number, unit: string }} length */
function inPx({ size, unit }) {
	if (unit === 'px') return size;
	if (unit === 'em' || unit === 'rem') return size * 16;
	return unit === 'pt' ? (size * 4) / 3 : null;
}

/** Whether a height is a control's, written out.
 * @param {string} value */
function isControlHeight(value) {
	const sizes = lengthsIn(value).map(inPx);
	// Measured against its container or the screen: not a control's.
	if (sizes.includes(null)) return false;
	if (/var\(\s*--control-h/.test(value)) return sizes.length > 0;
	return sizes.some(
		(size) => size !== null && size >= CONTROL_HEIGHT.min && size <= CONTROL_HEIGHT.max
	);
}

/** Whether one declaration writes out what a token should give.
 * @param {string} property
 * @param {string} value */
function isDrift(property, value) {
	if (COLOUR.test(value.replace(/url\([^)]*\)/g, ''))) return true;
	if (FONT_SIZE.test(property)) return SIZE_WORD.test(value) || lengthsIn(value).length > 0;
	if (RADIUS.test(property)) return lengthsIn(value).some(({ size }) => size > 0);
	return HEIGHT.test(property) && isControlHeight(value);
}

/** @param {string} css
 * @returns {[string, string][]} */
function declarationsIn(css) {
	const plain = css.replace(/\/\*[\s\S]*?\*\//g, '');
	// A value ends at `;`, at `}`, or at the end; one that ends at `{` was a selector.
	return [...plain.matchAll(/([\w-]+)\s*:\s*([^;{}]+)(?=[;}]|$)/g)].map((m) => [
		m[1].toLowerCase(),
		m[2]
			.replace(/!\s*important/i, '')
			.trim()
			.replace(/\s+/g, ' ')
	]);
}

/** Every literal found in a stylesheet, as `property: value`.
 * @param {string} css */
export function literalsIn(css) {
	return declarationsIn(css)
		.filter(([property, value]) => isDrift(property, value))
		.map(([property, value]) => `${property}: ${value}`);
}

/** The end of a `{…}` that opens at `at`, past any inside it.
 * @param {string} text
 * @param {number} at */
function closing(text, at) {
	let depth = 0;
	for (let i = at; i < text.length; i += 1) {
		if (text[i] === '{') depth += 1;
		else if (text[i] === '}' && --depth === 0) return i + 1;
	}
	return text.length;
}

/** An attribute's value that starts at `at`: what is in its quotes, or its `{…}`.
 * @param {string} text
 * @param {number} at */
function attributeAt(text, at) {
	const quote = text[at];
	if (quote === '{') return text.slice(at, closing(text, at));
	if (quote !== '"' && quote !== "'") return /^[^\s>]*/.exec(text.slice(at))?.[0] ?? '';
	let end = at + 1;
	while (end < text.length && text[end] !== quote) {
		end = text[end] === '{' ? closing(text, end) : end + 1;
	}
	return text.slice(at + 1, end);
}

/** The strings an expression may give: `big ? '40px' : '32px'` gives two.
 * @param {string} expression */
const stringsIn = (expression) =>
	[...expression.matchAll(/'([^']*)'|"([^"]*)"|`([^`]*)`/g)].map((m) => m[1] ?? m[2] ?? m[3]);

/** Words with `{…}` in them, the parts worked out at run time left out.
 * @param {string} words */
function still(words) {
	let out = '';
	for (let i = 0; i < words.length; i += 1) {
		if (words[i] === '{') i = closing(words, i) - 1;
		else out += words[i];
	}
	return out;
}

/** A component's comments, scripts, and stylesheets. One search for all three, so that the one
 *  that opens first counts: a `<script>` in a comment opens nothing, nor does a `<!--` in a
 *  script. */
const ASIDE = /<!--[\s\S]*?-->|<(script|style)\b[^>]*>([\s\S]*?)<\/\1\s*>/g;

/** A component's markup: the file without its scripts, styles, and comments.
 * @param {string} text */
const markupOf = (text) => text.replace(ASIDE, '');

/** Every literal in the inline styles and the SVG colours of a component's markup.
 * @param {string} text */
export function inlineLiteralsIn(text) {
	const markup = markupOf(text);
	/** @type {string[]} */
	const found = [];
	for (const match of markup.matchAll(
		/(?<=\s)(style(?::([\w-]+)(?:\|important)?)?|fill|stroke|stop-color|flood-color)=/g
	)) {
		const given = attributeAt(markup, match.index + match[0].length);
		// What is written out, and what an expression in it may give.
		const values = [still(given), ...(given.includes('{') ? stringsIn(given) : [])];
		for (const value of values) {
			if (match[1] === 'style') found.push(...literalsIn(value));
			else found.push(...literalsIn(`${match[2] ?? match[1]}: ${value}`));
		}
	}
	return found;
}

/** Every literal in one file.
 * @param {string} file
 * @param {string} text */
export function driftIn(file, text) {
	if (!file.endsWith('.svelte')) return literalsIn(text);
	const styles = [...text.matchAll(ASIDE)].filter((m) => m[1] === 'style').map((m) => m[2]);
	return [...styles.flatMap(literalsIn), ...inlineLiteralsIn(text)];
}

/** What to use instead of an element a page writes out itself.
 * @type {Record<string, string>} */
const COMPONENTS = {
	button: 'Button, Chip, ListButton, or TextLink',
	select: 'Select',
	input: 'TextField, SearchField, Checkbox, Switch, or Segmented',
	textarea: 'a component added there first'
};

/** The controls a component's markup writes out itself, as `<button>`.
 * @param {string} text */
export function rawControlsIn(text) {
	const names = new RegExp(`<(${Object.keys(COMPONENTS).join('|')})(?=[\\s/>])`, 'g');
	return [...markupOf(text).matchAll(names)].map((m) => `<${m[1]}>`);
}

/** What is in `list` beyond what `other` holds, one for one.
 * @param {string[]} list
 * @param {string[]} other */
function beyond(list, other) {
	const left = [...other];
	return list.filter((item) => {
		const at = left.indexOf(item);
		if (at >= 0) left.splice(at, 1);
		return at < 0;
	});
}

/** One line for each thing written out by hand that is not allowed, and for each allowance
 *  nothing uses.
 * @param {Map<string, string>} files each file's text by its path
 * @param {Record<string, string[]>} allowed */
export function problemsIn(files, allowed) {
	/** @type {string[]} */
	const problems = [];
	for (const [file, text] of files) {
		const page = file.endsWith('.svelte') && !file.startsWith('src/lib/ui/');
		const found = [...driftIn(file, text), ...(page ? rawControlsIn(text) : [])];
		for (const item of beyond(found, allowed[file] ?? [])) {
			const instead = COMPONENTS[/^<(\w+)>$/.exec(item)?.[1] ?? ''];
			problems.push(
				`${file}: ${item}. Use ${instead ? `${instead} from src/lib/ui/` : 'a token from src/app.css'}.`
			);
		}
		for (const item of beyond(allowed[file] ?? [], found)) {
			problems.push(`${file}: ${item} is allowed and no longer there. Take it off the list.`);
		}
	}
	for (const file of Object.keys(allowed)) {
		if (!files.has(file))
			problems.push(`${file} is allowed and no longer there. Take it off the list.`);
	}
	return problems;
}
