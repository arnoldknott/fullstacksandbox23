<script lang="ts">
	import Icon from '@iconify/svelte';
	import type { Attachment } from 'svelte/attachments';

	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { AccessHandler, Action } from '$lib/accessHandler';
	import type { SocketIO } from '$lib/socketio.svelte';
	import { initDropdown, initOverlay } from '$lib/userInterface';

	import ActionButton, { type ActionKind, positionOf } from './ActionButton.svelte';
	import ConnectDialog, {
		parentTypesOf,
		type RelatedConnections,
		resourceRelations,
		typeOfNamespace
	} from './ConnectDialog.svelte';
	import ShareItem from './ShareItem.svelte';

	let {
		resourceId,
		accessRight,
		socketio,
		entityType,
		actions = [Action.OWN, Action.WRITE, Action.CONNECT, Action.READ, undefined],
		related
	}: {
		resourceId: string;
		accessRight: Action | undefined;
		socketio: SocketIO;
		entityType?: 'presentation' | 'text' | 'number' | 'question' | 'file';
		actions?: (Action | undefined)[];
		// Defaults to own connections for all related types - opened only while the connect dialog is open:
		related?: RelatedConnections;
	} = $props();

	let connectRelated: RelatedConnections = $derived.by(() => {
		if (related) return related;
		const type = typeOfNamespace(socketio.namespace);
		if (!type) return {};
		return Object.fromEntries(
			[...parentTypesOf(type), ...resourceRelations[type]].map((relatedType) => [relatedType, true])
		);
	});

	// Order of this array is the rendering order of the buttons
	let kinds: ActionKind[] = $derived([
		...(entityType && (accessRight === Action.OWN || accessRight === Action.WRITE)
			? (['edit'] as const)
			: []),
		...(accessRight === Action.OWN || accessRight === Action.WRITE || accessRight === Action.CONNECT
			? (['connect'] as const)
			: []),
		...(accessRight === Action.OWN ? (['share', 'delete'] as const) : [])
	]);

	// Prefixed, so the selector stays valid for ids starting with a digit (UUIDs)
	let connectModalId = $derived(`connect-modal-${resourceId}`);

	let actionButtonShareMenu: HTMLElement | null = $state(null);

	// The dialog is mounted only while the modal is open, so its own connections close with the modal:
	let connectOpen = $state(false);
	const trackConnectModal: Attachment<HTMLElement> = (modal) => {
		const open = () => (connectOpen = true);
		const close = () => (connectOpen = false);
		modal.addEventListener('open.overlay', open);
		modal.addEventListener('close.overlay', close);
		return () => {
			modal.removeEventListener('open.overlay', open);
			modal.removeEventListener('close.overlay', close);
		};
	};
</script>

<div class="join inline-flex flex-row">
	{#each kinds as kind, index (kind)}
		{@const position = positionOf(index, kinds.length)}
		{#if kind === 'edit'}
			<!-- TBD: pass setup page as a parameter to the component, so that it can be used here -->
			<ActionButton
				{kind}
				{position}
				onclick={() =>
					entityType &&
					goto(resolve(`/(layout)/${entityType}/(protected)/setup/[id]`, { id: resourceId }))}
			>
				<!-- <span
					class="hidden 2xl:block">Edit</span
				> -->
			</ActionButton>
		{:else if kind === 'connect'}
			<ActionButton
				{kind}
				{position}
				aria-haspopup="dialog"
				aria-expanded="false"
				aria-controls={connectModalId}
				data-overlay="#{connectModalId}"
			/>
		{:else if kind === 'share'}
			<div
				class="dropdown join-item relative inline-flex [--auto-close:inside] [--placement:top]"
				bind:this={actionButtonShareMenu}
				{@attach initDropdown}
			>
				<ActionButton
					{kind}
					{position}
					id="action-share"
					class="dropdown-toggle w-full"
					aria-haspopup="menu"
					aria-expanded="false"
				>
					<!-- <span class="hidden 2xl:block"
					>Share</span
				> -->
					<Icon icon="tabler:chevron-up" class="dropdown-open:rotate-180 size-3" />
				</ActionButton>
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
		{:else}
			<ActionButton
				{kind}
				{position}
				name="id"
				onclick={() => !resourceId || socketio.deleteEntity(resourceId)}
			>
				<!-- <span class="hidden 2xl:block">Delete</span> -->
			</ActionButton>
		{/if}
	{/each}
</div>

{#if kinds.includes('connect')}
	<div
		id={connectModalId}
		class="overlay modal modal-middle overlay-open:opacity-100 hidden"
		role="dialog"
		tabindex="-1"
		{@attach initOverlay}
		{@attach trackConnectModal}
	>
		<div class="modal-dialog modal-dialog-xl overlay-open:opacity-100">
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
				<div class="modal-body">
					{#if connectOpen}
						<ConnectDialog {socketio} {resourceId} related={connectRelated} />
					{/if}
				</div>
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
