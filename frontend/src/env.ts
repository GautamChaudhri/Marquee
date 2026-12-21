/** The web server's environment variable, read through `$app/env/private` by
 *  `src/lib/server/env.ts` (https://svelte.dev/docs/kit/environment-variables).
 *
 *  Private (never sent to the browser) and not static (read when the server starts, never
 *  inlined into the build). It may be missing: the API address has a default. The web server
 *  holds no key: signing in asks the API for a session. */
import { defineEnvVars } from '@sveltejs/kit/env';

const optional = (value: string | undefined) => value;

export const variables = defineEnvVars({
	MARQUEE_API_URL: { public: false, static: false, schema: optional }
});
