<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onDestroy } from 'svelte';

	import { isKebabCase } from '$lib/entities';
	import type { StagedFile, StagedFiles } from '$lib/stagedFiles.svelte';

	let {
		staged,
		editable = false,
		sharedCategory = null
	}: { staged: StagedFiles; editable?: boolean; sharedCategory?: string | null } = $props();

	const titleId = $props.id();
	let dialog: HTMLDialogElement;
	let preview = $state<{ name: string; type: string; url: string; local: boolean }>();
	let previewError = $state('');
	let editing = $state<StagedFile>();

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

	const canPreview = (type: string) =>
		type.startsWith('image/') ||
		type.startsWith('audio/') ||
		type.startsWith('video/') ||
		type === 'application/pdf';

	const thumbnail = (file: File) => (node: HTMLImageElement) => {
		const url = URL.createObjectURL(file);
		node.src = url;
		return () => URL.revokeObjectURL(url);
	};

	const clearPreview = () => {
		if (preview?.local) URL.revokeObjectURL(preview.url);
		preview = undefined;
		previewError = '';
	};

	const openPreview = async (item: StagedFile) => {
		clearPreview();
		const { name, mediaType: type, file, contentUrl } = item;
		dialog.showModal();
		if (file) {
			preview = { name, type, url: URL.createObjectURL(file), local: true };
		} else if (contentUrl && type === 'application/pdf') {
			// Stored PDFs are served as downloads, so preview an in-memory copy instead:
			try {
				const response = await fetch(contentUrl);
				if (!response.ok) throw new Error(`status ${response.status}`);
				const url = URL.createObjectURL(await response.blob());
				if (dialog.open) preview = { name, type, url, local: true };
				else URL.revokeObjectURL(url);
			} catch {
				previewError = `${name} could not be loaded.`;
			}
		} else if (contentUrl) {
			preview = { name, type, url: contentUrl, local: false };
		}
	};

	onDestroy(clearPreview);
</script>

{#snippet fileSummary(item: StagedFile)}
	{#if item.mediaType.startsWith('image/') && item.file}
		<img {@attach thumbnail(item.file)} alt="" class="size-10 rounded-lg object-cover" />
	{:else if item.mediaType.startsWith('image/') && item.contentUrl}
		<img src={item.contentUrl} alt="" class="size-10 rounded-lg object-cover" />
	{:else}
		<Icon icon={iconForType(item.mediaType)} class="text-primary size-10 shrink-0" />
	{/if}
	<span class="min-w-0 grow">
		<span class="block truncate text-sm font-medium">{item.name}</span>
		<span class="text-base-content/60 block text-xs">
			{formatSize(item.size)}{item.stored && item.file ? ' · replaces stored content' : ''}
		</span>
	</span>
{/snippet}

{#if staged.items.length}
	<div class="mt-2 flex flex-col gap-2">
		<ul class="flex flex-col gap-2" aria-label="Selected and captured files">
			{#each staged.items as item, index (item)}
				<li class="bg-base-150 flex flex-col gap-2 rounded-xl p-2">
					<div class="flex items-center gap-3">
						{#if editing === item}
							<div class="input-filled input-primary grow">
								<input
									id={`${titleId}-${index}-name`}
									class="input"
									bind:value={item.name}
									required
									onkeydown={(event) => {
										if (event.key === 'Enter') {
											event.preventDefault();
											editing = undefined;
										}
									}}
								/>
								<label class="input-filled-label" for={`${titleId}-${index}-name`}>File name</label>
							</div>
						{:else if canPreview(item.mediaType)}
							<button
								type="button"
								class="hover:text-primary flex min-w-0 grow items-center gap-3 text-start"
								aria-haspopup="dialog"
								aria-label={`Preview ${item.name}`}
								onclick={() => openPreview(item)}
							>
								{@render fileSummary(item)}
							</button>
						{:else}
							<div class="flex min-w-0 grow items-center gap-3">
								{@render fileSummary(item)}
							</div>
						{/if}
						{#if editable}
							<button
								type="button"
								class="btn btn-circle btn-text btn-sm"
								aria-label={editing === item ? `Done renaming ${item.name}` : `Rename ${item.name}`}
								disabled={item.status === 'uploading' || item.status === 'processing'}
								onclick={() => (editing = editing === item ? undefined : item)}
							>
								<Icon icon={editing === item ? 'tabler:check' : 'tabler:pencil'} class="size-4" />
							</button>
						{/if}
						{#if item.file}
							<button
								type="button"
								class="btn btn-circle btn-text btn-sm"
								aria-label={`Remove ${item.name}`}
								disabled={item.status === 'uploading' || item.status === 'processing'}
								onclick={() => staged.remove(item)}
							>
								<Icon icon="tabler:x" class="size-4" />
							</button>
						{/if}
					</div>
					{#if editable && !staged.single}
						<div class="input-filled input-secondary w-full">
							<input
								id={`${titleId}-${index}-category`}
								class="input"
								value={item.category ?? sharedCategory ?? ''}
								oninput={(event) => (item.category = event.currentTarget.value)}
								aria-invalid={Boolean(item.category) && !isKebabCase(item.category ?? '')}
							/>
							<label class="input-filled-label" for={`${titleId}-${index}-category`}>
								Category for this file (optional)
							</label>
						</div>
					{/if}
					{#if item.status === 'uploading' || item.status === 'processing'}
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

<dialog
	bind:this={dialog}
	aria-labelledby={titleId}
	class="m-auto w-11/12 max-w-3xl overflow-visible bg-transparent backdrop:bg-black/50"
	onclose={clearPreview}
>
	<div class="modal-content bg-base-300 shadow-outline shadow">
		<div class="modal-header relative">
			<h3 id={titleId} class="modal-title mr-8 break-all">
				{preview?.name ?? 'File preview'}
			</h3>
			<button
				type="button"
				class="btn btn-circle btn-text btn-sm absolute end-3 top-3"
				aria-label="Close preview"
				onclick={() => dialog.close()}
			>
				<Icon icon="tabler:x" class="size-4" />
			</button>
		</div>
		{#if previewError}
			<p class="modal-body text-error" role="alert">{previewError}</p>
		{:else if preview}
			<div class="modal-body">
				{#if preview.type.startsWith('image/')}
					<img src={preview.url} alt={preview.name} class="mx-auto max-h-[65dvh] object-contain" />
				{:else if preview.type.startsWith('audio/')}
					<audio src={preview.url} controls class="w-full"></audio>
				{:else if preview.type.startsWith('video/')}
					<!-- svelte-ignore a11y_media_has_caption -->
					<video src={preview.url} controls playsinline class="max-h-[65dvh] w-full"></video>
				{:else}
					<object
						data={preview.url}
						type="application/pdf"
						aria-label={preview.name}
						class="h-[65dvh] w-full"
					>
						<p>Your browser cannot preview this PDF.</p>
					</object>
				{/if}
			</div>
		{/if}
	</div>
</dialog>

<style>
	audio::-webkit-media-controls-panel {
		background-color: var(--color-base-150);
	}
	audio::-webkit-media-controls-current-time-display,
	audio::-webkit-media-controls-time-remaining-display {
		color: var(--color-base-content);
	}
</style>
