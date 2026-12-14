/** Addresses of poster images. A thumbnail carries the poster's version, so the browser may
 *  keep it for a year: a new poster has a new version and so a new address. */
import type { Deployment, Poster } from '#lib/api/types.ts';

export type ThumbnailWidth = 160 | 320 | 640;

export function thumbnailUrl(
	poster: Pick<Poster, 'url' | 'version'>,
	width: ThumbnailWidth
): string {
	const params = new URLSearchParams({ width: String(width), v: poster.version });
	return `${poster.url}?${params}`;
}

/** Where the poster came from, as the page says it. A poster Marquee wrote was chosen by the
 *  owner when the newest write was theirs (a poster picked in a review, or put back), and by
 *  the deploy policy when the policy wrote it; without the newest write's `initiated_by` the
 *  page only names Marquee. With no poster there is no caption (`null`): the empty frame
 *  already says so. */
export function originLabel(
	origin: Poster['origin'] | null | undefined,
	chosenBy?: Deployment['initiated_by'] | null
): string | null {
	if (origin === 'marquee') {
		if (chosenBy === 'owner') return 'Source: Marquee · Chosen by owner';
		if (chosenBy === 'policy') return 'Source: Marquee · Deploy policy';
		return 'Source: Marquee';
	}
	if (origin === 'library') return 'Source: Owner';
	return null;
}
