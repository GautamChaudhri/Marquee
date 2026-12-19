/** Where a poster landed, in the taste map's detail panel: "Top pick", "Rank N" for any other
 *  ranked landing, or the Taste page's words for the rest. The legend and the Taste page's bar
 *  keep their ranges (Cards 2–3 and so on); only the panel names the rank itself. */
import type { MapPoint } from '#lib/api/types.ts';
import { landingKey, OUTCOMES } from '#lib/features/taste/evaluation.ts';

export function landingText(landing: MapPoint['landing']): string {
	const key = landingKey(landing);
	if (!key) return 'Not evaluated';
	const label = OUTCOMES.find((o) => o.key === key)?.label ?? key;
	if (key === 'top' || landing?.outcome !== 'ranked') return label;
	return landing.card ? `Design ${landing.card}` : label;
}
