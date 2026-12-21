<script lang="ts">
	import { onMount } from 'svelte';

	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import ActionButtons from '$components/ActionButtons.svelte';
	import AddEntityCard from '$components/AddEntityCard.svelte';
	import Card from '$components/Card.svelte';
	import Display from '$components/Display.svelte';
	import Table, { field, snippet, text } from '$components/Table.svelte';
	import Title from '$components/Title.svelte';
	import { Action } from '$lib/accessHandler';
	import { EntityType } from '$lib/entities';
	import { SocketIO, type SocketioStatus } from '$lib/socketio.svelte';
	import type { FileExtended } from '$lib/types';

	import IdBadge from '../../../(protected)/IdBadge.svelte';
	import type { PageData } from './$types';
	import FileForm from './FileForm.svelte';

	let { data }: { data: PageData } = $props();
	let socketio: SocketIO<FileExtended> | undefined = $state();
	let hideNewFile = $state(true);
	let connectionError = $state('');
	let operationError = $state('');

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
		{#snippet form(file, shareOptions)}
			<FileForm {file} {shareOptions} socketio={files} />
		{/snippet}
	</AddEntityCard>
{/if}

<Card id="existing-files" extraClasses="mt-6">
	{#snippet header()}
		<div class="flex items-center justify-between">
			<Title id="existingFiles">Overview</Title>
			{#if socketio && hideNewFile}
				<button
					class="btn btn-primary-container btn-gradient shadow-outline rounded-full shadow-sm"
					onclick={() => (hideNewFile = false)}
				>
					<span class="icon-[fa6-solid--plus] size-5"></span>
					Add new file
				</button>
			{/if}
		</div>
	{/snippet}

	{#if socketio}
		{#snippet fileNameCell(file: FileExtended)}
			<IdBadge id={file.id} />
			<a
				href={resolve('/(layout)/file/(protected)/setup/[id]', { id: file.id })}
				class="link link-primary link-animated block truncate"
			>
				{file.name}
			</a>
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
			selectionBoxes={false}
		/>
	{:else if !connectionError}
		<p class="label">Loading files…</p>
	{/if}
</Card>
