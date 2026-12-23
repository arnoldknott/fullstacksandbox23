<script lang="ts">
	import Icon from '@iconify/svelte';

	import type { SocketIO } from '$lib/socketio.svelte';
	import { initDropdown } from '$lib/userInterface';

	import ActionButton from './ActionButton.svelte';

	// Actions on all entities in the table's 'selected' selection:
	let { socketio }: { socketio: SocketIO } = $props();
</script>

<div class="join inline-flex flex-row">
	<div
		class="dropdown join-item relative inline-flex [--auto-close:inside] [--placement:top]"
		{@attach initDropdown}
	>
		<ActionButton
			kind="share"
			position="first"
			id="action-share"
			class="dropdown-toggle w-full"
			aria-haspopup="menu"
			aria-expanded="false"
		>
			<Icon icon="tabler:chevron-up" class="dropdown-open:rotate-180 size-3" />
		</ActionButton>
		<ul
			class="dropdown-menu bg-base-300 shadow-outline dropdown-open:opacity-100 hidden min-w-[15rem] shadow-xs"
			role="menu"
			aria-orientation="vertical"
			aria-labelledby="action-share"
		>
			<li>ShareOption 1</li>
			<li>ShareOption 2</li>
			<li>ShareOption 3</li>
		</ul>
	</div>
	<ActionButton
		kind="delete"
		position="last"
		aria-label="Delete selected"
		onclick={() =>
			// TBD: should it exclude the ones, where the user does not have owner rights, or just let the bakend reject the deletion?
			socketio.bulkDelete([...(socketio.selections.selected ?? [])])}
	/>
</div>
