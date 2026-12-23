import { readdirSync, readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

const UI = 'src/lib/ui';
const page = readFileSync('src/routes/reference/+page.svelte', 'utf8');

/** The page shows toasts by sending them: the one list of them is the layout's. */
const SHOWN_OTHERWISE = ['Toasts'];

it('shows every shared component on the reference page', () => {
	const components = readdirSync(UI)
		.filter((name) => name.endsWith('.svelte') && !name.endsWith('.test.svelte'))
		.map((name) => name.replace('.svelte', ''));
	expect(components).toContain('Button');
	expect(components.filter((name) => !new RegExp(`<${name}[\\s/>]`).test(page))).toEqual(
		SHOWN_OTHERWISE
	);
	expect(page).toContain("import { toast } from '#lib/stores/toast.ts'");
});
