<script lang="ts">
	import Table, {
		countIcon,
		field,
		icon,
		snippet,
		type TableColumn,
		text,
		value
	} from '$components/Table.svelte';
	import { EntityContainer } from '$lib/entityContainer.svelte';
	import type { DemoResourceExtended } from '$lib/types';

	type Workshop = DemoResourceExtended & {
		room: string;
		seats: number;
		minutes: number;
		track: string;
	};

	const entityContainer = new EntityContainer<Workshop>();
	entityContainer.entities = [
		{ id: '1', name: 'Sketching', room: 'Studio A', seats: 8, minutes: 45, track: 'Design' },
		{ id: '2', name: 'Prototyping', room: 'Studio B', seats: 0, minutes: 60, track: 'Design' },
		{ id: '3', name: 'Data storytelling', room: 'Lab 1', seats: 5, minutes: 90, track: 'Data' },
		{
			id: '4',
			name: 'Interview practice',
			room: 'Lab 2',
			seats: 0,
			minutes: 30,
			track: 'Research'
		},
		{ id: '5', name: 'Usability testing', room: 'Lab 2', seats: 3, minutes: 60, track: 'Research' }
	];

	const availableSelection = 'available';
	entityContainer.addSelection(
		availableSelection,
		entityContainer.entities.filter((workshop) => workshop.seats > 0).map((workshop) => workshop.id)
	);

	let showAvailable = $state(false);
	let selectionBoxes = $state(true);
	let displaySelection = $derived(showAvailable ? availableSelection : undefined);
	let visibleCount = $derived(entityContainer.getSelectedEntities(displaySelection).length);
	let selectedCount = $derived(new Set(entityContainer.selections.selected).size);

	const columns: TableColumn<Workshop>[] = [
		{ header: text('Workshop'), cell: field<Workshop>('name') },
		{ header: icon('tabler:door'), cell: field<Workshop>('room') },
		{ header: countIcon('tabler:armchair'), cell: field<Workshop>('seats') },
		{ header: snippet(statusHeader), cell: snippet<Workshop>(statusCell) },
		{ header: text('Track'), cell: field<Workshop>('track') },
		{
			header: text('Duration'),
			cell: value<Workshop>((workshop) => `${workshop.minutes} min`)
		}
	];
</script>

{#snippet statusHeader()}
	<span class="font-semibold">Availability</span>
{/snippet}

{#snippet statusCell(workshop: Workshop)}
	<span class={workshop.seats > 0 ? 'badge badge-soft badge-success' : 'badge badge-soft'}>
		{workshop.seats > 0 ? 'Open' : 'Full'}
	</span>
{/snippet}

{#snippet menu()}
	<th colspan={columns.length}>
		Showing {visibleCount} of {entityContainer.entities.length} workshops · {selectedCount} selected
	</th>
{/snippet}

<div class="mb-4 flex flex-wrap gap-4">
	<label class="label gap-2">
		<input type="checkbox" class="switch switch-accent" bind:checked={showAvailable} />
		Show available workshops only
	</label>
	<label class="label gap-2">
		<input type="checkbox" class="switch switch-accent" bind:checked={selectionBoxes} />
		Show row selection boxes
	</label>
</div>

<Table {columns} {entityContainer} {menu} {displaySelection} {selectionBoxes} />
