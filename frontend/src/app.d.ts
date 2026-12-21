// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
	namespace App {
		// interface Error {}
		interface Locals {
			/** The session token the request's cookie carries, once the API has said it is valid. */
			sessionToken?: string;
		}
		interface LibraryHeader {
			title: string;
			countLabel?: string;
		}
		interface PageData {
			libraryHeader?: LibraryHeader;
		}
		// interface PageState {}
		// interface Platform {}
	}
}

export {};
