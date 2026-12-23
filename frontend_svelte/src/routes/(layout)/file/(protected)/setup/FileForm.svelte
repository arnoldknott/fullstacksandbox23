<script lang="ts">
	import ConnectDialog from '$components/ConnectDialog.svelte';
	import FileDropZone from '$components/FileDropZone.svelte';
	import FileList from '$components/FileList.svelte';
	import FormElement from '$components/FormElement.svelte';
	import MediaCapture, { mediaCaptureIcons } from '$components/MediaCapture.svelte';
	import ShareItem from '$components/ShareItem.svelte';
	import Tabs, { type TabDefinition } from '$components/Tabs.svelte';
	import { Action } from '$lib/accessHandler';
	import { isKebabCase } from '$lib/entities';
	import type { SocketIO } from '$lib/socketio.svelte';
	import type { StagedFiles } from '$lib/stagedFiles.svelte';
	import type { AccessShareOption, FileExtended } from '$lib/types';

	let {
		file,
		shareOptions,
		socketio,
		staged
	}: {
		file: FileExtended;
		shareOptions: AccessShareOption[];
		socketio: SocketIO<FileExtended>;
		staged: StagedFiles;
	} = $props();

	const formId = $props.id();
	// Matches the frontend server's BODY_SIZE_LIMIT of 2G:
	const maxSizeMegaBytes = 2048;

	const fileTabs: TabDefinition[] = [
		{
			name: 'upload',
			icon: 'tabler:file-upload',
			title: 'Upload',
			body: uploadBody
		},
		{
			name: 'audio',
			icon: mediaCaptureIcons.audio,
			title: 'Audio',
			body: audioBody
		},
		{
			name: 'photo',
			icon: mediaCaptureIcons.photo,
			title: 'Picture',
			body: pictureBody
		},
		{
			name: 'video',
			icon: mediaCaptureIcons.video,
			title: 'Video',
			body: videoBody
		}
	];

	let canShare = $derived(
		file.id.startsWith('new_') || socketio.accessRights[file.id] === Action.OWN
	);
	let canLink = $derived(
		file.id.startsWith('new_') ||
			socketio.accessRights[file.id] === Action.OWN ||
			socketio.accessRights[file.id] === Action.WRITE ||
			socketio.accessRights[file.id] === Action.CONNECT
	);
</script>

{#snippet uploadBody()}
	<FileDropZone bind:files={staged.files} multiple={!staged.single} {maxSizeMegaBytes} />
{/snippet}
{#snippet audioBody()}<MediaCapture mediaType="audio" bind:files={staged.files} />{/snippet}
{#snippet pictureBody()}<MediaCapture mediaType="photo" bind:files={staged.files} />{/snippet}
{#snippet videoBody()}<MediaCapture mediaType="video" bind:files={staged.files} />{/snippet}
<div class="grid gap-x-6 lg:grid-cols-2">
	<div class="min-w-0">
		<FormElement title={staged.single ? 'File content' : 'Files'}>
			<Tabs content={fileTabs} />
			<FileList {staged} editable sharedCategory={file.category} />
			<p class="text-base-content/60 mt-2 text-sm">
				{staged.single
					? 'A new upload or capture replaces the stored content when you save.'
					: 'Each file is uploaded as a separate File when you save.'}
			</p>
		</FormElement>
		<FormElement title="Language">
			<div class="label">
				<span class="icon-[fluent-color--warning-24] size-4"></span>
				Language selection is not implemented yet. New files have no language by default.
			</div>
		</FormElement>
	</div>
	<div class="min-w-0">
		<FormElement title="Common Category">
			{#snippet description()}
				Enables grouping of several data under one category.Use lowercase letters, digits and
				hyphens only.{staged.single
					? ''
					: ' Prefills every file; a category edited on a file overrides it.'}
			{/snippet}
			<div class="input-filled input-secondary w-full">
				<input
					id={`${formId}-category`}
					class="input"
					bind:value={file.category}
					aria-invalid={Boolean(file.category) && !isKebabCase(file.category ?? '')}
				/>
				<label class="input-filled-label" for={`${formId}-category`}>Category</label>
			</div>
		</FormElement>
		{#if canLink}
			<FormElement title="Common Connections">
				<ConnectDialog />
			</FormElement>
		{/if}
		{#if canShare}
			<FormElement title="Common Access">
				<ul class="bg-base-150 shadow-base-shadow overflow-y-auto rounded-lg p-2 shadow-inner">
					{#each shareOptions as shareOption, i (i)}
						<ShareItem
							resourceId={file.id}
							{shareOption}
							{socketio}
							actions={[Action.OWN, Action.WRITE, Action.CONNECT, Action.READ, undefined]}
							wide
						/>
					{/each}
				</ul>
			</FormElement>
		{/if}
	</div>
</div>
