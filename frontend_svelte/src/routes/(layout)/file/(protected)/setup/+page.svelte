<script lang="ts">
	import { onMount } from 'svelte';

	import { page } from '$app/state';
	import ActionButton from '$components/ActionButton.svelte';
	import ActionButtons from '$components/ActionButtons.svelte';
	import AddEntityCard from '$components/AddEntityCard.svelte';
	import Display from '$components/Display.svelte';
	import EntitySection from '$components/EntitySection.svelte';
	import FilePreview, { canPreview } from '$components/FilePreview.svelte';
	import SelectionActionButtons from '$components/SelectionActionButtons.svelte';
	import Table, { field, snippet, text } from '$components/Table.svelte';
	import { Action } from '$lib/accessHandler';
	import { EntityType } from '$lib/entities';
	import { SocketIO, type SocketioStatus } from '$lib/socketio.svelte';
	import { fileContentUrl } from '$lib/stagedFiles.svelte';
	import type { FileExtended } from '$lib/types';

	import IdBadge from '../../../(protected)/IdBadge.svelte';
	import type { PageData } from './$types';
	import FileForm from './FileForm.svelte';

	let { data }: { data: PageData } = $props();
	let socketio: SocketIO<FileExtended> | undefined = $state();
	let hideNewFile = $state(true);
	let connectionError = $state('');
	let operationError = $state('');
	let filePreview: FilePreview;
	// Table columns before the actions column, for the header menu row:
	const fileColumns = 5;

	onMount(() => {
		if (!data.session?.sessionId) {
			connectionError = 'A signed-in session is required to manage files.';
			return;
		}
		hideNewFile = page.url.searchParams.get('new') !== 'true';
		const files = new SocketIO<FileExtended>(
			{
				namespace: '/file',
				sessionId: data.session.sessionId,
				queryParams: {
					'request-access-data': true,
					'identity-ids': data.payload.identities.map(({ id }) => id).join(',')
				}
			},
			{
				snapshot: data.payload.snapshot,
				template: { name: '', category: null, language: null, access_right: Action.OWN }
			}
		);
		files.identities = data.payload.identities;
		files.client.on('connect', () => (connectionError = ''));
		files.client.on('connect_error', () => (connectionError = 'Could not connect to files.'));
		files.client.on('status', (status: SocketioStatus) => {
			operationError = 'error' in status ? 'File action failed. Check access and metadata.' : '';
		});
		socketio = files;
		return () => files.client.disconnect();
	});
</script>

<Display id="overview-files">Files</Display>

{#if connectionError || operationError}
	<p class="label text-error" role="alert">{connectionError || operationError}</p>
{/if}

{#if socketio}
	{@const files = socketio}
	<AddEntityCard socketio={files} entityType={EntityType.FILE} bind:hidden={hideNewFile}>
		{#snippet form(file, shareOptions, staged)}
			{#if staged}
				<FileForm {file} {shareOptions} socketio={files} {staged} />
			{/if}
		{/snippet}
	</AddEntityCard>
{/if}

<div class="mt-6">
	<EntitySection
		id="existing-files"
		title="Overview"
		entityLabel="file"
		bind:hideNew={hideNewFile}
		showAdd={!!socketio && hideNewFile}
	>
		{#snippet preview()}
			<p class="bg-warning text-warning-content rounded-lg p-4">
				Preview mode is not developed yet
			</p>
		{/snippet}
		{#snippet grid()}
			<p class="bg-warning text-warning-content rounded-lg p-4">
				Grid view mode is not developed yet
			</p>
		{/snippet}
		{#snippet list()}
			<p class="bg-warning text-warning-content rounded-lg p-4">
				List view mode is not developed yet
			</p>
		{/snippet}
		{#snippet table()}
			{#if socketio}
				{#snippet fileNameCell(file: FileExtended)}
					<div class="flex items-center gap-2">
						<ActionButton
							kind="preview"
							aria-label={`Preview ${file.name}`}
							aria-haspopup="dialog"
							disabled={!canPreview(file.media_type)}
							onclick={() =>
								filePreview.open({
									name: file.name,
									type: file.media_type,
									contentUrl: fileContentUrl(file)
								})}
						/>
						<div class="min-w-0">
							<IdBadge id={file.id} />
							<span class="block truncate">{file.name}</span>
						</div>
					</div>
				{/snippet}
				{#snippet fileActionsCell(file: FileExtended)}
					{#if socketio}
						<ActionButtons
							resourceId={file.id}
							accessRight={socketio.accessRights[file.id]}
							{socketio}
							entityType={EntityType.FILE}
						/>
					{/if}
				{/snippet}
				{#snippet tableMenu()}
					<th colspan={fileColumns}></th>
					<th class="text-end">
						{#if socketio}<SelectionActionButtons {socketio} />{/if}
					</th>
				{/snippet}
				<Table
					columns={[
						{ header: text('File name'), cell: snippet(fileNameCell), cellClass: 'max-w-0' },
						{ header: text('Category'), cell: field<FileExtended>('category') },
						{ header: text('Language'), cell: field<FileExtended>('language') },
						{ header: text('Media type'), cell: field<FileExtended>('media_type') },
						{ header: text('Size (bytes)'), cell: field<FileExtended>('size') },
						{
							header: text('Actions'),
							cell: snippet(fileActionsCell),
							headerClass: 'w-px text-center',
							cellClass: 'w-px text-center whitespace-nowrap'
						}
					]}
					entityContainer={socketio}
					menu={tableMenu}
				/>
			{:else if !connectionError}
				<p class="label">Loading files…</p>
			{/if}
		{/snippet}
	</EntitySection>
</div>

<FilePreview bind:this={filePreview} />
