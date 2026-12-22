<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onDestroy } from 'svelte';

	let { files = $bindable<File[]>([]) }: { files?: File[] } = $props();

	const titleId = $props.id();
	let dialog: HTMLDialogElement;
	let preview = $state<{ file: File; url: string }>();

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
		if (preview) URL.revokeObjectURL(preview.url);
		preview = undefined;
	};

	const openPreview = (file: File) => {
		preview = { file, url: URL.createObjectURL(file) };
		dialog.showModal();
	};

	onDestroy(clearPreview);
</script>

{#snippet fileSummary(file: File)}
	{#if file.type.startsWith('image/')}
		<img {@attach thumbnail(file)} alt="" class="size-10 rounded-lg object-cover" />
	{:else}
		<Icon icon={iconForType(file.type)} class="text-primary size-10 shrink-0" />
	{/if}
	<span class="min-w-0 grow">
		<span class="block truncate text-sm font-medium">{file.name}</span>
		<span class="text-base-content/60 block text-xs">{formatSize(file.size)}</span>
	</span>
{/snippet}

{#if files.length}
	<div class="mt-2 flex flex-col gap-2">
		<ul class="flex flex-col gap-2" aria-label="Selected and captured files">
			{#each files as file, index (index)}
				<li class="bg-base-150 flex items-center gap-3 rounded-xl p-2">
					{#if canPreview(file.type)}
						<button
							type="button"
							class="hover:text-primary flex min-w-0 grow items-center gap-3 text-start"
							aria-haspopup="dialog"
							aria-label={`Preview ${file.name}`}
							onclick={() => openPreview(file)}
						>
							{@render fileSummary(file)}
						</button>
					{:else}
						<div class="flex min-w-0 grow items-center gap-3">
							{@render fileSummary(file)}
						</div>
					{/if}
					<button
						type="button"
						class="btn btn-circle btn-text btn-sm"
						aria-label={`Remove ${file.name}`}
						onclick={() => (files = files.filter((_, position) => position !== index))}
					>
						<Icon icon="tabler:x" class="size-4" />
					</button>
				</li>
			{/each}
		</ul>
		<button type="button" class="btn btn-text btn-sm self-end" onclick={() => (files = [])}>
			Clear all
		</button>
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
				{preview?.file.name ?? 'File preview'}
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
		{#if preview}
			<div class="modal-body">
				{#if preview.file.type.startsWith('image/')}
					<img
						src={preview.url}
						alt={preview.file.name}
						class="mx-auto max-h-[65dvh] object-contain"
					/>
				{:else if preview.file.type.startsWith('audio/')}
					<audio src={preview.url} controls class="w-full"></audio>
				{:else if preview.file.type.startsWith('video/')}
					<!-- svelte-ignore a11y_media_has_caption -->
					<video src={preview.url} controls playsinline class="max-h-[65dvh] w-full"></video>
				{:else}
					<object
						data={preview.url}
						type="application/pdf"
						aria-label={preview.file.name}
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
