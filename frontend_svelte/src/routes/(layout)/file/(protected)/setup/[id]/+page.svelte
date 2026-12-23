<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onMount } from 'svelte';

	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import AddEntityCard from '$components/AddEntityCard.svelte';
	import Card from '$components/Card.svelte';
	import Display from '$components/Display.svelte';
	import { Action } from '$lib/accessHandler';
	import { EntityType } from '$lib/entities';
	import { SocketIO, type SocketioStatus } from '$lib/socketio.svelte';
	import type { FileExtended } from '$lib/types';

	import FileForm from '../FileForm.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let socketio: SocketIO<FileExtended> | undefined = $state();
	let connectionError = $state('');
	let operationError = $state('');
	let initialFile = $derived(data.payload.snapshot.entities[0]);
	let file = $derived(
		socketio ? socketio.entities.find(({ id }) => id === initialFile.id) : initialFile
	);
	let accessRight = $derived(socketio?.accessRights[initialFile.id]);
	let canEdit = $derived(accessRight === Action.OWN || accessRight === Action.WRITE);

	onMount(() => {
		if (!data.session?.sessionId) {
			connectionError = 'A signed-in session is required to manage files.';
			return;
		}
		const files = new SocketIO<FileExtended>(
			{
				namespace: '/file',
				sessionId: data.session.sessionId,
				queryParams: { 'request-access-data': true }
			},
			{ snapshot: data.payload.snapshot }
		);
		files.identities = data.payload.identities;
		files.client.on('connect', () => (connectionError = ''));
		files.client.on('connect_error', () => (connectionError = 'Could not connect to files.'));
		files.client.on('status', (status: SocketioStatus) => {
			operationError = 'error' in status ? 'File action failed. Check access and metadata.' : '';
		});
		files.client.on('deleted', (deletedId: string) => {
			if (deletedId === initialFile.id) goto(resolve('/(layout)/file/(protected)/setup'));
		});
		socketio = files;
		return () => files.client.disconnect();
	});
</script>

<Display id="file-name">{file?.name ?? 'File'}</Display>
<a
	href={resolve('/(layout)/file/(protected)/setup')}
	class="btn btn-primary btn-gradient shadow-outline mx-4 rounded-full"
>
	<span class="icon-[tabler--chevron-left]"></span>
	Go to all files
</a>

{#if connectionError || operationError}
	<p class="label text-error" role="alert">{connectionError || operationError}</p>
{/if}

{#if file}
	<Card id="file-metadata" title="File metadata" extraClasses="mt-6">
		<dl class="grid gap-2 sm:grid-cols-2">
			<div>
				<dt>Media type</dt>
				<dd>{file.media_type}</dd>
			</div>
			<div>
				<dt>Size (bytes)</dt>
				<dd>{file.size}</dd>
			</div>
			{#if !canEdit}
				<div>
					<dt>Category</dt>
					<dd>{file.category ?? 'Not set'}</dd>
				</div>
			{/if}
			<div>
				<dt>Language</dt>
				<dd>{file.language ?? 'Not set'}</dd>
			</div>
		</dl>
		<a
			href={resolve('/api/files/[fileId]/content', { fileId: file.id })}
			download={file.name}
			class="btn btn-secondary-container btn-gradient shadow-outline mt-4 rounded-full shadow"
		>
			<Icon icon="tabler:download" class="size-5" />
			Download
		</a>
	</Card>
	{#if socketio && canEdit}
		{@const files = socketio}
		<AddEntityCard
			socketio={files}
			entityType={EntityType.FILE}
			entityId={file.id}
			title={() => 'Edit file metadata'}
		>
			{#snippet form(entity, shareOptions, staged)}
				{#if staged}
					<FileForm file={entity} {shareOptions} socketio={files} {staged} />
				{/if}
			{/snippet}
		</AddEntityCard>
	{/if}
{:else}
	<p class="label">This file is no longer available.</p>
{/if}
