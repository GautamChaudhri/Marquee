/** For the component tests beside this file. */
import { createRawSnippet, type Snippet } from 'svelte';

/** A snippet that draws `html`: one element. */
export function markup(html: string): Snippet {
	return createRawSnippet(() => ({ render: () => html }));
}

/** A snippet that draws words. */
export function words(text: string): Snippet {
	return markup(`<span>${text}</span>`);
}
