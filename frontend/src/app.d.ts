// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
	namespace App {
		// interface Error {}
		interface Locals {
			/** The session token the request's cookie carries, once the API has said it is valid. */
			sessionToken?: string;
			/** No valid session, and none is needed: developer mode is on. */
			open?: boolean;
			/** A script's credential from an `/api/*` request's own header, passed on as it is
			 *  for the API to decide; the cookie is not read then. */
			scriptCredential?: string;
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
