<script lang="ts">
	import Icon from '@iconify/svelte';
	let {
		files = $bindable<File[]>([]),
		accept = '',
		multiple = true,
		maxSizeMegaBytes = 10
	}: { files?: File[]; accept?: string; multiple?: boolean; maxSizeMegaBytes?: number } = $props();

	let fileInput: HTMLInputElement;
	let errors: string[] = $state([]);
	// dragenter/dragleave also fire for child elements, so count them to avoid flickering:
	let dragDepth = $state(0);
	const dragging = $derived(dragDepth > 0);

	const matchesAccept = (file: File) => {
		if (!accept) return true;
		return accept.split(',').some((pattern) => {
			const trimmed = pattern.trim().toLowerCase();
			if (trimmed.startsWith('.')) return file.name.toLowerCase().endsWith(trimmed);
			if (trimmed.endsWith('/*')) return file.type.startsWith(trimmed.slice(0, -1));
			return file.type === trimmed;
		});
	};

	const addFiles = (selection: FileList | undefined | null) => {
		if (!selection) return;
		errors = [];
		const incoming = multiple ? Array.from(selection) : Array.from(selection).slice(0, 1);
		const accepted: File[] = [];
		for (const file of incoming) {
			if (!matchesAccept(file)) {
				errors.push(`${file.name}: file type not accepted`);
			} else if (file.size > maxSizeMegaBytes * 1024 * 1024) {
				errors.push(`${file.name}: larger than ${maxSizeMegaBytes} MB`);
			} else {
				accepted.push(file);
			}
		}
		if (accepted.length) files = multiple ? [...files, ...accepted] : accepted;
	};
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
		<Icon icon="tabler:file-upload" class="text-primary size-10" />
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
				<Icon icon="tabler:download" class="me-2 size-6" />Drop files here
			</div>
		{/if}
	</div>

	{#each errors as error (error)}
		<p class="text-error text-sm">
			<Icon icon="tabler:alert-triangle" class="size-4 align-middle" />
			{error}
		</p>
	{/each}
</div>
