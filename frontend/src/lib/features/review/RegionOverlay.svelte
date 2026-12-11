<script lang="ts">
	import type { CandidateEvidence } from '#lib/api/types.ts';
	import { boxesOf } from './evidence';
	import { pointsAttr, scalePolygon, type Frame } from './rejected';

	/** The reader's boxes, drawn over the picture they were read on: the title's area in one
	 *  colour, other text in another (filled where it counted against the poster, a plain line
	 *  where its count is not the point), and text that did not count in a neutral grey.
	 *  Decorative: the same text is listed beside the picture.
	 *
	 *  The record's polygons are in the frame of the 500 px file; `shown` is the size of the
	 *  copy on screen (the large one when the run kept it), and the boxes are scaled to it. */
	let { evidence, shown }: { evidence: CandidateEvidence; shown: Frame | null } = $props();

	const frame = $derived(evidence.frame);
	const target = $derived(shown ?? frame);
	const boxes = $derived.by(() => {
		if (!frame || !target) return [];
		return boxesOf(evidence).map((box) => ({
			points: pointsAttr(scalePolygon(box.polygon, frame, target)),
			kind: box.kind
		}));
	});
</script>

{#if target && boxes.length > 0}
	<svg
		class="overlay"
		viewBox="0 0 {target.width} {target.height}"
		preserveAspectRatio="none"
		aria-hidden="true"
		data-testid="reader-boxes"
	>
		{#each boxes as box, i (i)}
			<polygon class="halo" points={box.points} />
			<polygon class={box.kind} points={box.points} data-kind={box.kind} />
		{/each}
	</svg>
{/if}

<style>
	.overlay {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		pointer-events: none;
	}
	polygon {
		fill: none;
		vector-effect: non-scaling-stroke;
		stroke-linejoin: round;
	}
	.halo {
		stroke: var(--ocr-halo);
		stroke-width: 4;
	}
	.title {
		stroke: var(--ocr-title);
		stroke-width: 2;
		fill: color-mix(in srgb, var(--ocr-title) 12%, transparent);
	}
	.counted {
		stroke: var(--ocr-other);
		stroke-width: 2;
		fill: color-mix(in srgb, var(--ocr-other) 14%, transparent);
	}
	.uncounted {
		stroke: var(--ocr-uncounted);
		stroke-width: 1.5;
	}
	.text {
		stroke: var(--ocr-other);
		stroke-width: 1.5;
	}
</style>
