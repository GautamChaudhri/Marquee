/** Where a poster came from, as every page says it. Mediux's rules ask that a poster's
 *  creator is named and that the service is written "Mediux"; Marquee names the creator
 *  beside the poster being looked at (see SourceLine), not under every card of a grid. */

export type Provider = 'tmdb' | 'fanart' | 'mediux';

export const PROVIDERS: Provider[] = ['tmdb', 'fanart', 'mediux'];

export const PROVIDER_LABELS: Record<Provider, string> = {
	tmdb: 'TMDB',
	fanart: 'fanart.tv',
	mediux: 'Mediux'
};

export function providerLabel(provider: string | null | undefined): string {
	return PROVIDER_LABELS[(provider ?? 'tmdb') as Provider] ?? provider ?? 'TMDB';
}

/** "Source: Mediux · Creator: sexten", or "Source: TMDB" when the source names no one. */
export function sourceText(provider: string | null | undefined, creator?: string | null): string {
	const source = `Source: ${providerLabel(provider)}`;
	return creator ? `${source} · Creator: ${creator}` : source;
}

/** "Size: 2000 × 3000", the poster's pixels at its source. */
export function sizeText(size: { width: number; height: number }): string {
	return `Size: ${size.width} × ${size.height}`;
}

/** The sources present among a run's candidates, in Marquee's order, with how many each. */
export function sourceCounts(
	items: { provider?: string | null }[]
): { provider: Provider; count: number }[] {
	const counts = new Map<Provider, number>();
	for (const item of items) {
		const provider = (item.provider ?? 'tmdb') as Provider;
		counts.set(provider, (counts.get(provider) ?? 0) + 1);
	}
	return PROVIDERS.filter((p) => counts.has(p)).map((p) => ({
		provider: p,
		count: counts.get(p)!
	}));
}

export interface ProviderReport {
	state: 'asked' | 'skipped' | 'failed';
	reason?: string | null;
	found?: number;
	downloaded?: number;
	errors?: number;
}

/** One line per source of a run's report: "fanart.tv: Skipped (No project key)". */
export function reportLine(provider: string, report: ProviderReport): string {
	const name = providerLabel(provider);
	if (report.state === 'skipped')
		return `${name}: Skipped${report.reason ? ` (${report.reason})` : ''}`;
	if (report.state === 'failed')
		return `${name}: Failed${report.reason ? ` (${report.reason})` : ''}`;
	const errors = report.errors ? ` · Errors: ${report.errors}` : '';
	return `${name}: Found ${report.found ?? 0} · Downloaded ${report.downloaded ?? 0}${errors}`;
}
