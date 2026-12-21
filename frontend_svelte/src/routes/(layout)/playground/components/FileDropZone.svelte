<script lang="ts">
	import { onDestroy } from 'svelte';

	type SelectedFile = { id: string; file: File; previewUrl?: string };

	let {
		accept = '',
		multiple = true,
		maxSizeMegaBytes = 10
	}: { accept?: string; multiple?: boolean; maxSizeMegaBytes?: number } = $props();

	let fileInput: HTMLInputElement;
	let selectedFiles: SelectedFile[] = $state([]);
	let errors: string[] = $state([]);
	// dragenter/dragleave also fire for child elements, so count them to avoid flickering:
	let dragDepth = $state(0);
	const dragging = $derived(dragDepth > 0);

	const formatSize = (bytes: number) =>
		bytes < 1024 * 1024
			? `${(bytes / 1024).toFixed(1)} kB`
			: `${(bytes / 1024 / 1024).toFixed(1)} MB`;

	const matchesAccept = (file: File) => {
		if (!accept) return true;
		return accept.split(',').some((pattern) => {
			const trimmed = pattern.trim().toLowerCase();
			if (trimmed.startsWith('.')) return file.name.toLowerCase().endsWith(trimmed);
			if (trimmed.endsWith('/*')) return file.type.startsWith(trimmed.slice(0, -1));
			return file.type === trimmed;
		});
	};

	const addFiles = (files: FileList | File[] | null | undefined) => {
		if (!files) return;
		errors = [];
		const incoming = multiple ? Array.from(files) : Array.from(files).slice(0, 1);
		if (!multiple) clearFiles();
		for (const file of incoming) {
			if (!matchesAccept(file)) {
				errors.push(`${file.name}: file type not accepted`);
			} else if (file.size > maxSizeMegaBytes * 1024 * 1024) {
				errors.push(`${file.name}: larger than ${maxSizeMegaBytes} MB`);
			} else {
				selectedFiles.push({
					id: crypto.randomUUID(),
					file,
					previewUrl: file.type.startsWith('image/') ? URL.createObjectURL(file) : undefined
				});
			}
		}
	};

	const removeFile = (id: string) => {
		const index = selectedFiles.findIndex((selected) => selected.id === id);
		if (index === -1) return;
		const [removed] = selectedFiles.splice(index, 1);
		if (removed.previewUrl) URL.revokeObjectURL(removed.previewUrl);
	};

	const clearFiles = () => {
		selectedFiles.forEach((selected) => {
			if (selected.previewUrl) URL.revokeObjectURL(selected.previewUrl);
		});
		selectedFiles = [];
	};

	const iconForType = (type: string) => {
		if (type.startsWith('video/')) return 'icon-[tabler--movie]';
		if (type.startsWith('audio/')) return 'icon-[tabler--music]';
		if (type === 'application/pdf') return 'icon-[tabler--file-type-pdf]';
		return 'icon-[tabler--file]';
	};

	onDestroy(clearFiles);
</script>

<div class="flex flex-col gap-2">
	<div
		class="border-base-content/30 hover:border-primary focus-visible:outline-primary bg-base-150 shadow-base-shadow relative flex min-h-40 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed p-4 text-center shadow-inner transition-colors"
		class:border-primary={dragging}
		role="button"
		tabindex="0"
		aria-label="Select files or drop them here"
		onclick={() => fileInput.click()}
		onkeydown={(event) => {
			if (event.key === 'Enter' || event.key === ' ') {
				event.preventDefault();
				fileInput.click();
			}
		}}
		ondragenter={(event) => {
			event.preventDefault();
			dragDepth++;
		}}
		ondragover={(event) => event.preventDefault()}
		ondragleave={() => (dragDepth = Math.max(0, dragDepth - 1))}
		ondrop={(event) => {
			event.preventDefault();
			dragDepth = 0;
			addFiles(event.dataTransfer?.files);
		}}
		onpaste={(event) => addFiles(event.clipboardData?.files)}
	>
		<span class="icon-[tabler--cloud-upload] text-primary size-10"></span>
		<p class="text-base-content">
			<span class="text-primar">Click to select</span>, drag and drop, or paste
		</p>
		<p class="text-base-content/60 text-sm">
			{accept ? `Accepted: ${accept} · ` : ''}
		</p>
		<p class="text-base-content/60 text-sm">
			max. {maxSizeMegaBytes} MB per file
		</p>
		<!-- Fallback: the native file selector, opened by click or keyboard -->
		<input
			bind:this={fileInput}
			type="file"
			class="hidden"
			{accept}
			{multiple}
			onchange={(event) => {
				addFiles(event.currentTarget.files);
				// allow selecting the same file again after removing it:
				event.currentTarget.value = '';
			}}
		/>
		{#if dragging}
			<div
				class="bg-primary/15 text-primary pointer-events-none absolute inset-0 flex items-center justify-center rounded-2xl text-lg font-semibold backdrop-blur-[2px]"
			>
				<span class="icon-[tabler--download] me-2 size-6"></span>Drop files here
			</div>
		{/if}
	</div>

	{#each errors as error (error)}
		<p class="text-error text-sm">
			<span class="icon-[tabler--alert-triangle] size-4 align-middle"></span>
			{error}
		</p>
	{/each}

	{#if selectedFiles.length > 0}
		<ul class="flex flex-col gap-2">
			{#each selectedFiles as selected (selected.id)}
				<li class="bg-base-150 flex items-center gap-3 rounded-xl p-2">
					{#if selected.previewUrl}
						<img
							src={selected.previewUrl}
							alt={selected.file.name}
							class="size-10 rounded-lg object-cover"
						/>
					{:else}
						<span class="{iconForType(selected.file.type)} text-primary size-10"></span>
					{/if}
					<div class="min-w-0 grow">
						<p class="truncate text-sm font-medium">{selected.file.name}</p>
						<p class="text-base-content/60 text-xs">{formatSize(selected.file.size)}</p>
					</div>
					<button
						type="button"
						class="btn btn-circle btn-text btn-sm"
						aria-label="Remove {selected.file.name}"
						onclick={() => removeFile(selected.id)}
					>
						<span class="icon-[tabler--x] size-4"></span>
					</button>
				</li>
			{/each}
		</ul>
		<button type="button" class="btn btn-text btn-sm self-end" onclick={clearFiles}
			>Clear all</button
		>
	{/if}
</div>
