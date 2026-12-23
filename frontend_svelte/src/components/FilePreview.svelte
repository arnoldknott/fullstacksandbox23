<script lang="ts" module>
	export type PreviewSource = {
		name: string;
		type: string;
		/** Local content, such as a new selection or capture. */
		file?: File;
		/** Address of stored content. */
		contentUrl?: string;
	};

	export const canPreview = (type: string) =>
		type.startsWith('image/') ||
		type.startsWith('audio/') ||
		type.startsWith('video/') ||
		type === 'application/pdf';
</script>

<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onDestroy } from 'svelte';

	const titleId = $props.id();
	let dialog: HTMLDialogElement;
	let preview = $state<{ name: string; type: string; url: string; local: boolean }>();
	let previewError = $state('');

	const clearPreview = () => {
		if (preview?.local) URL.revokeObjectURL(preview.url);
		preview = undefined;
		previewError = '';
	};

	export const open = async ({ name, type, file, contentUrl }: PreviewSource) => {
		clearPreview();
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
