/** A poster's placement in the taste map's detail panel: "Top pick", "Design N" for any other
 *  ranked one, or the Taste page's words for the rest. The legend and the Taste page's bar
 *  keep their ranges (Designs 2–3 and so on); only the panel names the design itself. */
import type { MapPoint } from '#lib/api/types.ts';
import { landingKey, OUTCOMES } from '#lib/features/taste/evaluation.ts';

export function landingText(landing: MapPoint['landing']): string {
	const key = landingKey(landing);
	if (!key) return 'Not evaluated';
	const label = OUTCOMES.find((o) => o.key === key)?.label ?? key;
	if (key === 'top' || landing?.outcome !== 'ranked') return label;
	return landing.card ? `Design ${landing.card}` : label;
}
