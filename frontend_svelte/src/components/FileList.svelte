<script lang="ts">
	import Icon from '@iconify/svelte';
	import type { Attachment } from 'svelte/attachments';
	import { on } from 'svelte/events';

	import { AccessHandler, Action } from '$lib/accessHandler';
	import type { SocketIO } from '$lib/socketio.svelte';
	import type { StagedFile, StagedFiles } from '$lib/stagedFiles.svelte';
	import type { AccessPolicy, FileExtended, Identity } from '$lib/types';
	import { initDropdown, initOverlay } from '$lib/userInterface';

	import ActionButton, { type ActionKind, positionOf } from './ActionButton.svelte';
	import CategoryBadge from './CategoryBadge.svelte';
	import ConnectDialog, { type RelatedConnections } from './ConnectDialog.svelte';
	import FilePreview, { canPreview } from './FilePreview.svelte';
	import Modal from './Modal.svelte';
	import ShareItem from './ShareItem.svelte';

	let {
		staged,
		editable = false,
		sharedCategory = null,
		connectable = false,
		socketio,
		related = {},
		identities,
		sharedAccess = []
	}: {
		staged: StagedFiles;
		editable?: boolean;
		sharedCategory?: string | null;
		// Lets each new file get its own connections besides the common ones:
		connectable?: boolean;
		// Holds the pending files with their pending connections:
		socketio?: SocketIO<FileExtended>;
		related?: RelatedConnections;
		// With identities, each new file can override the shared (common) access:
		identities?: Identity[];
		sharedAccess?: AccessPolicy[];
	} = $props();

	const shareActions = [Action.OWN, Action.WRITE, Action.CONNECT, Action.READ, undefined];

	const actionsOf = (item: StagedFile): ActionKind[] => [
		...(editable ? (['edit'] as const) : []),
		...(connectable && item.file && !staged.single ? (['connect'] as const) : []),
		...(identities && item.file && !staged.single ? (['share'] as const) : []),
		...(item.file ? (['delete'] as const) : [])
	];

	const titleId = $props.id();
	// Prefixed, so the overlay selector stays valid if the generated id starts with a digit:
	const connectModalId = `connect-${titleId}`;
	let filePreview: FilePreview;
	let connecting = $state<StagedFile>();
	// Unmounts the dialog with the modal, so its own connections close as well:
	const releaseOnClose: Attachment<HTMLElement> = (modal) =>
		on(modal, 'close.overlay', () => (connecting = undefined));
	let renaming = $state<StagedFile>();
	let renameFrom = $state('');

	const startRename = (item: StagedFile) => {
		if (renaming) finishRename();
		renameFrom = item.name;
		renaming = item;
	};

	const finishRename = (cancel = false) => {
		if (renaming && (cancel || !renaming.name.trim())) renaming.name = renameFrom;
		renaming = undefined;
	};

	const focus = (node: HTMLInputElement) => node.focus();

	const formatSize = (bytes: number) =>
		bytes < 1024 * 1024
			? `${(bytes / 1024).toFixed(1)} kB`
			: `${(bytes / 1024 / 1024).toFixed(1)} MB`;

	const iconForType = (type: string) => {
		if (type.startsWith('video/')) return 'tabler:movie';
		if (type.startsWith('audio/')) return 'tabler:music';
		if (type === 'application/pdf') return 'tabler:file-type-pdf';
		return 'tabler:file';
	};

	const thumbnail = (file: File) => (node: HTMLImageElement) => {
		const url = URL.createObjectURL(file);
		node.src = url;
		return () => URL.revokeObjectURL(url);
	};
</script>

{#snippet thumbnailOf(item: StagedFile)}
	{#if item.mediaType.startsWith('image/') && item.file}
		<img {@attach thumbnail(item.file)} alt="" class="size-12 shrink-0 rounded-lg object-cover" />
	{:else if item.mediaType.startsWith('image/') && item.contentUrl}
		<img src={item.contentUrl} alt="" class="size-12 shrink-0 rounded-lg object-cover" />
	{:else}
		<Icon icon={iconForType(item.mediaType)} class="text-primary size-12 shrink-0" />
	{/if}
{/snippet}

{#if staged.items.length}
	<div class="mt-2 flex flex-col gap-2">
		<ul class="flex flex-col gap-2" aria-label="Selected and captured files">
			{#each staged.items as item, index (item)}
				{@const busy = item.status === 'uploading' || item.status === 'processing'}
				<li class="bg-base-150 flex items-start gap-3 rounded-xl p-2">
					{#if canPreview(item.mediaType)}
						<button
							type="button"
							class="shrink-0 rounded-lg hover:opacity-80"
							aria-haspopup="dialog"
							aria-label={`Preview ${item.name}`}
							onclick={() =>
								filePreview.open({
									name: item.name,
									type: item.mediaType,
									file: item.file,
									contentUrl: item.contentUrl
								})}
						>
							{@render thumbnailOf(item)}
						</button>
					{:else}
						{@render thumbnailOf(item)}
					{/if}
					<div class="flex min-w-0 grow flex-col gap-1">
						{#if renaming === item}
							<input
								id={`${titleId}-${index}-name`}
								class="input input-sm grow"
								aria-label={`File name of ${renameFrom}`}
								bind:value={item.name}
								required
								{@attach focus}
								onkeydown={(event) => {
									if (event.key === 'Enter') {
										event.preventDefault();
										finishRename();
									} else if (event.key === 'Escape') {
										event.preventDefault();
										finishRename(true);
									}
								}}
							/>
						{:else}
							<span class="min-w-0 grow truncate text-sm font-medium" title={item.name}>
								{item.name}
							</span>
						{/if}
						<span class="text-base-content/60 text-xs">
							{formatSize(item.size)}{item.stored && item.file ? ' · replaces stored content' : ''}
						</span>
						{#if busy}
							<div
								class="progress h-2"
								role="progressbar"
								aria-label={`Uploading ${item.name}`}
								aria-valuemin="0"
								aria-valuemax="100"
								aria-valuenow={Math.round(item.progress * 100)}
							>
								<div
									class="progress-bar progress-primary"
									class:progress-striped={item.status === 'processing'}
									class:progress-animated={item.status === 'processing'}
									style:width={`${Math.round(item.progress * 100)}%`}
								></div>
							</div>
							<span class="text-base-content/60 text-xs">
								{item.status === 'processing'
									? 'Processing on the server…'
									: `${Math.round(item.progress * 100)}% uploaded`}
							</span>
						{:else if item.status === 'error'}
							<p class="text-error text-xs" role="alert">{item.error}</p>
						{/if}
					</div>
					<div class="flex shrink-0 flex-col items-end gap-3">
						{#if actionsOf(item).length > 0}
							{@const kinds = actionsOf(item)}
							<div
								role="group"
								aria-label={`Actions for ${item.name}`}
								class="join inline-flex shrink-0"
							>
								{#each kinds as kind, actionIndex (kind)}
									{@const position = positionOf(actionIndex, kinds.length)}
									{#if kind === 'edit'}
										<ActionButton
											{kind}
											{position}
											disabled={busy}
											onclick={() => (renaming === item ? finishRename() : startRename(item))}
										/>
									{:else if kind === 'connect'}
										<ActionButton
											{kind}
											{position}
											aria-haspopup="dialog"
											aria-controls={connectModalId}
											data-overlay={`#${connectModalId}`}
											disabled={busy}
											onclick={() => (connecting = item)}
										/>
									{:else if kind === 'share'}
										<div
											class="dropdown join-item relative inline-flex [--auto-close:inside] [--placement:bottom-end]"
											{@attach initDropdown}
										>
											<ActionButton
												{kind}
												{position}
												id={`${titleId}-${index}-share`}
												class="dropdown-toggle"
												aria-haspopup="menu"
												aria-expanded="false"
												disabled={busy}
											>
												<Icon icon="tabler:chevron-down" class="dropdown-open:rotate-180 size-3" />
											</ActionButton>
											<ul
												class="dropdown-menu bg-base-300 shadow-outline dropdown-open:opacity-100 hidden min-w-[15rem] shadow-xs"
												role="menu"
												aria-orientation="vertical"
												aria-labelledby={`${titleId}-${index}-share`}
											>
												{#each AccessHandler.createShareOptions(identities, item.accessPolicies(sharedAccess)) ?? [] as shareOption (shareOption.identity_id ?? 'public')}
													<ShareItem
														resourceId={item.id}
														{shareOption}
														actions={shareActions}
														onshare={(action) => item.share(sharedAccess, shareOption, action)}
													/>
												{/each}
												{#if item.hasOwnAccess}
													<li class="dropdown-footer">
														<button
															type="button"
															class="btn btn-text btn-sm dropdown-item text-secondary"
															onclick={() => item.useCommonAccess()}
														>
															<Icon icon="tabler:arrow-back-up" class="size-4" />
															Use common access
														</button>
													</li>
												{/if}
											</ul>
										</div>
									{:else}
										<ActionButton
											{kind}
											{position}
											disabled={busy}
											onclick={() => staged.remove(item)}
										/>
									{/if}
								{/each}
							</div>
						{/if}
						{#if editable && !staged.single}
							<CategoryBadge
								bind:category={item.category}
								inherited={sharedCategory}
								disabled={busy}
								name={item.name}
							/>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
		{#if !staged.single}
			<button
				type="button"
				class="btn btn-gradient btn-error-container shadow-base-shadow btn-sm self-end rounded-full shadow-sm"
				onclick={() => staged.clear()}
			>
				<Icon icon="tabler:trash" class="size-4" />
				Clear all
			</button>
		{/if}
	</div>
{/if}

<FilePreview bind:this={filePreview} />

<Modal
	id={connectModalId}
	title={`Connect ${connecting?.name ?? ''}`}
	aria-labelledby={`${connectModalId}-header`}
	{@attach initOverlay}
	{@attach releaseOnClose}
>
	{#if connecting && socketio}
		<!-- Connections of this file add to the common connections: -->
		<ConnectDialog {socketio} resourceId={connecting.id} {related} />
	{/if}
</Modal>
