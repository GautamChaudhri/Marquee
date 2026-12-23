<script lang="ts">
	import Badge from '#lib/ui/Badge.svelte';

	/** The mark of a run whose posters were neither checked nor ranked, and of a poster chosen
	 *  from one, wherever either is shown. `filled` is for one that sits on a poster. */
	let { filled = false }: { filled?: boolean } = $props();
</script>

<Badge {filled} title="Not checked or ranked" testid="unranked-badge">Unranked</Badge>
