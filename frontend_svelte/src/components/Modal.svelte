<script lang="ts">
	import Icon from '@iconify/svelte';
	import type { Snippet } from 'svelte';
	import type { HTMLAttributes } from 'svelte/elements';

	import Title from './Title.svelte';

	let {
		id,
		header,
		title,
		children,
		footer,
		...rest
	}: {
		id: string;
		header?: Snippet;
		title?: string;
		closeButton?: boolean;
		children: Snippet;
		footer?: Snippet;
		hidden?: boolean;
	} & HTMLAttributes<HTMLElement> = $props();

	// const propsId = $props.id();
</script>

<div
	{id}
	class="overlay modal modal-middle overlay-open:opacity-100 hidden"
	role="dialog"
	tabindex="-1"
	{...rest}
>
	<div class="modal-dialog overlay-open:opacity-100">
		<div class="modal-content bg-base-300 shadow-outline shadow">
			{#if header}
				<div class="modal-header">
					{@render header()}
				</div>
			{:else if title}
				<div class="modal-header">
					<Title id={id + '-header'}>{title}</Title>
					<button
						type="button"
						class="btn btn-circle btn-text btn-sm absolute end-3 top-3"
						aria-label="Close"
						data-overlay={'#' + id}
					>
						<Icon icon="tabler:x" class="size-4" />
					</button>
				</div>
			{/if}

			<div class="modal-body">
				{@render children()}
			</div>
			{#if footer}
				<div class="modal-footer">
					{@render footer()}
				</div>
			{/if}
		</div>
	</div>
</div>
