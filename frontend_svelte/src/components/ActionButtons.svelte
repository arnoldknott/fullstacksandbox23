<script lang="ts">
	import Icon from '@iconify/svelte';
	import type { Snippet } from 'svelte';

	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { AccessHandler, Action } from '$lib/accessHandler';
	import type { SocketIO } from '$lib/socketio.svelte';
	import { initDropdown, initOverlay } from '$lib/userInterface';

	import ShareItem from './ShareItem.svelte';

	let {
		resourceId,
		accessRight,
		socketio,
		entityType,
		actions = [Action.OWN, Action.WRITE, Action.CONNECT, Action.READ, undefined]
	}: {
		resourceId: string;
		accessRight: Action | undefined;
		socketio: SocketIO;
		entityType?: 'presentation' | 'text' | 'number' | 'question' | 'file';
		actions?: (Action | undefined)[];
	} = $props();

	// Order of this array is the rendering order of the buttons
	let buttons: Snippet<[string]>[] = $derived([
		...(entityType && (accessRight === Action.OWN || accessRight === Action.WRITE)
			? [editButton]
			: []),
		...(accessRight === Action.OWN || accessRight === Action.WRITE || accessRight === Action.CONNECT
			? [linkButton]
			: []),
		...(accessRight === Action.OWN ? [shareButton, deleteButton] : [])
	]);

	const getRoundedClass = (index: number, count: number): string => {
		if (count === 1) return 'rounded-full';
		if (index === 0) return 'rounded-l-full';
		if (index === count - 1) return 'rounded-r-full';
		return 'rounded-none';
	};

	// Prefixed, so the selector stays valid for ids starting with a digit (UUIDs)
	let connectModalId = $derived(`connect-modal-${resourceId}`);

	let actionButtonShareMenu: HTMLElement | null = $state(null);
</script>

{#snippet editButton(roundedClass: string)}
	<button
		class="btn btn-secondary-container btn-gradient btn-sm text-secondary-container-content join-item shadow-outline {roundedClass} shadow-sm"
		aria-label="Edit"
		// TBD: pass setup page as a parameter to the component, so that it can be used here
		onclick={() =>
			entityType &&
			goto(resolve(`/(layout)/${entityType}/(protected)/setup/[id]`, { id: resourceId }))}
	>
		<Icon icon="material-symbols:edit-outline-rounded" class="size-4" />
		<!-- <span
			class="hidden 2xl:block">Edit</span
		> -->
	</button>
{/snippet}

{#snippet linkButton(roundedClass: string)}
	<button
		type="button"
		class="btn btn-secondary-container btn-gradient btn-sm text-secondary-container-content join-item shadow-outline {roundedClass} shadow-sm"
		aria-label="Connect"
		aria-haspopup="dialog"
		aria-expanded="false"
		aria-controls={connectModalId}
		data-overlay="#{connectModalId}"
	>
		<Icon icon="tabler:social" class="size-4" />
	</button>
{/snippet}

{#snippet shareButton(roundedClass: string)}
	<div
		class="dropdown join-item relative inline-flex [--auto-close:inside] [--placement:top]"
		bind:this={actionButtonShareMenu}
		{@attach initDropdown}
	>
		<button
			id="action-share"
			class="dropdown-toggle btn btn-secondary-container btn-gradient btn-sm text-secondary-container-content shadow-outline w-full {roundedClass} shadow-sm"
			aria-haspopup="menu"
			aria-expanded="false"
			aria-label="Share with"
		>
			<Icon icon="tabler:heart-handshake" class="size-4" />
			<!-- <span class="hidden 2xl:block"
			>Share</span
		> -->
			<Icon icon="tabler:chevron-up" class="dropdown-open:rotate-180 size-3" />
		</button>
		<ul
			class="dropdown-menu bg-base-300 shadow-outline dropdown-open:opacity-100 hidden min-w-[15rem] shadow-xs"
			role="menu"
			aria-orientation="vertical"
			aria-labelledby="action-share"
		>
			{#each AccessHandler.createShareOptions(socketio.identities, socketio.accessPolicies[resourceId]) as shareOption, i (i)}
				<ShareItem
					{resourceId}
					{shareOption}
					{socketio}
					{actions}
					closeShareMenu={() => window.HSDropdown.close(actionButtonShareMenu)}
				/>
			{/each}
			<!-- <li class="dropdown-footer gap-2">
						<button
							class="btn dropdown-item btn-text text-secondary content-center justify-start"
							>... more options</button
						>
					</li> -->
		</ul>
	</div>
{/snippet}

{#snippet deleteButton(roundedClass: string)}
	<button
		class="btn btn-error-container btn-gradient btn-sm bg-error-container/70 hover:bg-error-container/50 focus:bg-error-container/50 text-error-container-content join-item shadow-outline {roundedClass} border-0 shadow-sm"
		aria-label="Delete"
		name="id"
		onclick={() => !resourceId || socketio.deleteEntity(resourceId)}
	>
		<Icon icon="tabler:trash" class="size-4" />
		<!-- <span class="hidden 2xl:block">Delete</span> -->
	</button>
{/snippet}

<div class="join inline-flex flex-row">
	{#each buttons as button, index (button)}
		{@render button(getRoundedClass(index, buttons.length))}
	{/each}
</div>

{#if buttons.includes(linkButton)}
	<div
		id={connectModalId}
		class="overlay modal modal-middle overlay-open:opacity-100 hidden"
		role="dialog"
		tabindex="-1"
		{@attach initOverlay}
	>
		<div class="modal-dialog overlay-open:opacity-100">
			<div class="modal-content bg-base-300 shadow-outline shadow">
				<div class="modal-header">
					<h3 class="modal-title">Connect</h3>
					<button
						type="button"
						class="btn btn-circle btn-text btn-sm absolute end-3 top-3"
						aria-label="Close"
						data-overlay="#{connectModalId}"
					>
						<Icon icon="tabler:x" class="size-4" />
					</button>
				</div>
				<div class="modal-body"></div>
				<div class="modal-footer">
					<button
						type="button"
						class="btn btn-secondary btn-gradient shadow-outline"
						data-overlay="#{connectModalId}">Close</button
					>
				</div>
			</div>
		</div>
	</div>
{/if}
