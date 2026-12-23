<script lang="ts" module>
	import type { Snippet } from 'svelte';
	/** Definition of a tab. */
	export type TabDefinition = {
		name: string;
		icon?: string;
		title?: string;
		body: Snippet;
	};
</script>

<script lang="ts">
	import Icon from '@iconify/svelte';

	import { initTabs } from '$lib/userInterface';

	let {
		content,
		activeTab = content[0].name
	}: {
		content: TabDefinition[];
		activeTab?: string;
	} = $props();

	const tabsId = $props.id();

	const navigateSources = (event: KeyboardEvent, index: number) => {
		const count = content.length;
		let next: number;
		switch (event.key) {
			case 'ArrowLeft':
				next = (index + count - 1) % count;
				break;
			case 'ArrowRight':
				next = (index + 1) % count;
				break;
			case 'Home':
				next = 0;
				break;
			case 'End':
				next = count - 1;
				break;
			default:
				return;
		}
		event.preventDefault();
		activeTab = content[next].name;
		document.getElementById(`${tabsId}-${activeTab}-head`)?.focus();
	};
</script>

<div class="bg-base-150 shadow-base-shadow @container overflow-y-auto rounded-lg shadow-inner">
	<div
		class="tabs tabs-lifted tabs-secondary m-0!"
		// class="tabs tabs-lifted to-secondary m-1 rounded-lg bg-linear-to-b from-transparent"
		// class="tabs tabs-lifted to-secondary m-1 bg-linear-to-b from-transparent"
		aria-label="Tabs"
		role="tablist"
		aria-orientation="horizontal"
		{@attach initTabs}
	>
		{#each content as { name, title, icon }, index (name)}
			<button
				type="button"
				// class="tab tab-secondary active w-full"
				class="tab w-full"
				class:active={activeTab === name}
				id={`${tabsId}-${name}-head`}
				role="tab"
				data-tab={`#${tabsId}-${name}-tab`}
				aria-label={title}
				aria-controls={`${tabsId}-${name}-tab`}
				aria-selected={activeTab === name}
				tabindex={activeTab === name ? 0 : -1}
				onclick={() => (activeTab = name)}
				onkeydown={(event) => navigateSources(event, index)}
			>
				{#if icon}<Icon {icon} class="mr-2 size-4" aria-hidden="true"></Icon>{/if}
				<span class="hidden @sm:inline">{title}</span>
			</button>
		{/each}
	</div>
	<div class="h-fit p-2">
		{#each content as { name, body } (name)}
			<div
				id={`${tabsId}-${name}-tab`}
				class="h-full overflow-scroll"
				role="tabpanel"
				aria-labelledby={`${tabsId}-${name}-head`}
				hidden={activeTab !== name}
			>
				{#if activeTab === name}
					{@render body()}
				{/if}
			</div>
		{/each}
	</div>
</div>
