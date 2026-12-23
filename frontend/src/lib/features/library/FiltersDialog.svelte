<script lang="ts">
	import Button from '#lib/ui/Button.svelte';
	import Checkbox from '#lib/ui/Checkbox.svelte';
	import Field from '#lib/ui/Field.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Select from '#lib/ui/Select.svelte';
	import { effectiveOrder, isAdjusted, type LibraryFilters } from './filters';

	/** The Library's filters and its sort. Every choice applies at once: the page's address
	 *  holds them, and the grid behind reads the movies again. Reset puts them all back and
	 *  leaves the search text alone. */
	let {
		filters,
		onChange,
		onReset,
		onClose
	}: {
		filters: LibraryFilters;
		onChange: (changes: Partial<LibraryFilters>) => void;
		onReset: () => void;
		onClose: () => void;
	} = $props();

	const order = $derived(effectiveOrder(filters));

	/** Reset is off once nothing differs, and a button that is off cannot keep the keyboard's
	 *  place: the popup itself takes it. */
	function reset(e: MouseEvent & { currentTarget: HTMLButtonElement }) {
		e.currentTarget.closest<HTMLElement>('[role="dialog"]')?.focus();
		onReset();
	}
</script>

<Modal label="Filters and sort" {onClose} maxWidth="460px" testid="filters-dialog">
	{#snippet head()}<ModalHead label="Filters and sort" {onClose} />{/snippet}

	<div class="groups">
		<div class="group">
			<GroupHeading title="Filters" as="h3" />
			<div class="fields">
				<Field label="Poster">
					<Select
						value={filters.poster}
						onchange={(poster) => onChange({ poster })}
						options={[
							{ value: 'any', label: 'Any' },
							{ value: 'yes', label: 'Present' },
							{ value: 'no', label: 'Missing' }
						]}
					/>
				</Field>
				<Field label="Origin">
					<Select
						value={filters.origin}
						onchange={(origin) => onChange({ origin })}
						options={[
							{ value: 'any', label: 'Any' },
							{ value: 'library', label: 'Yours' },
							{ value: 'marquee', label: 'Marquee' }
						]}
					/>
				</Field>
				<Field label="Runs">
					<Select
						value={filters.run}
						onchange={(run) => onChange({ run })}
						options={[
							{ value: 'any', label: 'Any' },
							{ value: 'yes', label: 'Has run' },
							{ value: 'no', label: 'Never run' }
						]}
					/>
				</Field>
				<Field label="Review">
					<Select
						value={filters.review}
						onchange={(review) => onChange({ review })}
						options={[
							{ value: 'any', label: 'Any' },
							{ value: 'yes', label: 'Awaiting' },
							{ value: 'no', label: 'Not awaiting' }
						]}
					/>
				</Field>
				<Field label="Text settings">
					<Select
						value={filters.text}
						onchange={(text) => onChange({ text })}
						data-testid="filter-text"
						options={[
							{ value: 'any', label: 'Any' },
							{ value: 'custom', label: 'Movie-specific' }
						]}
					/>
				</Field>
			</div>
			<Checkbox
				label="Include unavailable"
				checked={filters.unavailable}
				onchange={(unavailable) => onChange({ unavailable })}
				testid="show-unavailable"
			/>
		</div>

		<div class="group">
			<GroupHeading title="Sort" as="h3" />
			<div class="sort">
				<div class="by">
					<Field label="Sort by">
						<!-- Another sort starts in its own direction: titles from A, dates from the newest. -->
						<Select
							value={filters.sort}
							onchange={(sort) => onChange({ sort, order: null })}
							options={[
								{ value: 'title', label: 'Title' },
								{ value: 'year', label: 'Year' },
								{ value: 'added', label: 'Added' }
							]}
						/>
					</Field>
				</div>
				<div class="direction">
					<Field label="Direction">
						{#snippet children({ id })}
							<div>
								<Segmented
									labelledby="{id}-label"
									value={order}
									onchange={(next) => onChange({ order: next })}
									options={[
										{ value: 'asc', label: 'Ascending' },
										{ value: 'desc', label: 'Descending' }
									]}
									testid="sort-direction"
								/>
							</div>
						{/snippet}
					</Field>
				</div>
			</div>
		</div>
	</div>

	{#snippet footStart()}
		<Button disabled={!isAdjusted(filters)} onclick={reset}>Reset</Button>
	{/snippet}
	{#snippet foot()}<Button onclick={onClose}>Close</Button>{/snippet}
</Modal>

<style>
	.groups {
		display: flex;
		flex-direction: column;
		gap: var(--space-20);
	}
	.group {
		display: flex;
		flex-direction: column;
		align-items: stretch;
		gap: var(--space-12);
	}
	.fields {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: var(--space-12);
	}
	/* The columns of the filters above; a line for each where the direction does not fit one. */
	.sort {
		--half: calc(50% - var(--space-12) / 2);
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-12);
	}
	.by {
		flex: 1 1 var(--half);
		min-width: 0;
	}
	.direction {
		flex: none;
		min-width: var(--half);
	}
</style>
