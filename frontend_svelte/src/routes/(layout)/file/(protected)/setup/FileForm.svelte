<script lang="ts">
	import FormElement from '$components/FormElement.svelte';
	import ShareItem from '$components/ShareItem.svelte';
	import { Action } from '$lib/accessHandler';
	import { isKebabCase } from '$lib/entities';
	import type { SocketIO } from '$lib/socketio.svelte';
	import type { AccessShareOption, FileExtended } from '$lib/types';

	let {
		file,
		shareOptions,
		socketio
	}: {
		file: FileExtended;
		shareOptions: AccessShareOption[];
		socketio: SocketIO<FileExtended>;
	} = $props();

	const formId = $props.id();
	let canShare = $derived(
		file.id.startsWith('new_') || socketio.accessRights[file.id] === Action.OWN
	);
</script>

<div class="grid gap-x-6 lg:grid-cols-2">
	<div class="min-w-0">
		<FormElement title="File name" mandatory>
			<div class="input-filled input-primary w-full">
				<input id={`${formId}-name`} class="input" bind:value={file.name} required />
				<label class="input-filled-label" for={`${formId}-name`}>File name</label>
			</div>
		</FormElement>
		<FormElement title="Category">
			{#snippet description()}
				Optional. Use lowercase letters, digits and hyphens only.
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
		<FormElement title="Language">
			<div class="label">
				<span class="icon-[fluent-color--warning-24] size-4"></span>
				Language selection is not implemented yet. New files have no language by default.
			</div>
		</FormElement>
	</div>
	{#if canShare}
		<FormElement title="Access">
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
