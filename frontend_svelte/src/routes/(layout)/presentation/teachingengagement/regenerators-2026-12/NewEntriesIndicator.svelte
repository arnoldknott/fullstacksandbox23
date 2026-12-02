<script lang="ts">
	import Icon from '@iconify/svelte';
	import { onMount, tick } from 'svelte';
	import { fade } from 'svelte/transition';

	let { entries, list }: { entries: { id: string }[]; list: HTMLUListElement | undefined } =
		$props();
	let hasNewEntries = $state(false);
	let watching = $state(false);
	let previousIds = new Set<string>();

	onMount(() => {
		let mounted = true;
		// Let the initial snapshot and its sorted selection finish hydrating.
		void tick().then(() => {
			if (!mounted) return;
			previousIds = new Set(entries.map((entry) => entry.id));
			watching = true;
		});
		return () => {
			mounted = false;
		};
	});

	$effect(() => {
		if (!watching) return;
		const ids = entries.map((entry) => entry.id);
		if (ids.some((id) => !previousIds.has(id))) hasNewEntries = true;
		previousIds = new Set(ids);
	});

	$effect(() => {
		const target = list;
		if (!target) return;
		const dismiss = () => {
			hasNewEntries = false;
		};
		target.addEventListener('scroll', dismiss, { passive: true });
		return () => target.removeEventListener('scroll', dismiss);
	});
</script>

{#if hasNewEntries}
	<button
		type="button"
		class="btn btn-circle btn-primary-container btn-sm shadow-base-shadow border-primary absolute right-3 bottom-3 z-10 shadow shadow-lg"
		aria-label="Scroll to new declaration entries"
		title="New entries below"
		onclick={() => {
			hasNewEntries = false;
			list?.scrollTo({ top: list.scrollHeight, behavior: 'smooth' });
		}}
		transition:fade={{ duration: 600 }}
	>
		<Icon icon="fa6-solid:arrow-down" class="size-4" />
	</button>
{/if}
