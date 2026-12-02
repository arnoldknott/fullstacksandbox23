<script lang="ts">
	import Icon from '@iconify/svelte';
	import { type Snippet } from 'svelte';

	// import { SvelteMap } from 'svelte/reactivity';

	let {
		children,
		part,
		color = 'secondary',
		section,
		title,
		coloring,
		hideProgressBar = false,
		header,
		footerLeft,
		footerRight,
		debug
	}: {
		children: Snippet;
		part?: string;
		color?: string;
		section?: string;
		title?: string;
		coloring?: { background: string; text: string };
		header?: Snippet;
		footerLeft?: Snippet;
		footerRight?: Snippet;
		hideProgressBar?: boolean;
		debug?: boolean;
	} = $props();

	type ContentItem = {
		part: string;
		icon?: string;
		title: string;
	};
	type ProgressBarItem = ContentItem & {
		icon: string;
	};
	let content: ContentItem[] = [
		// {
		// 	part: 'checkin',
		// 	// icon: 'akar-icons:map',
		// 	title: 'Check in'
		// },
		// {
		// 	part: 'overview',
		// 	// icon: 'akar-icons:map',
		// 	title: 'Overview'
		// },
		{
			part: 'context',
			icon: 'stash:circle-dot',
			title: 'Context'
		},
		// {
		// 	part: 'before',
		// 	icon: 'game-icons:ancient-ruins',
		// 	title: 'Before'
		// },
		{
			part: 'inspiration',
			icon: 'glyphs:books-bold',
			title: 'Inspiration'
		},
		{
			part: 'implementation',
			icon: 'carbon:development',
			title: 'Implementation'
		},
		{
			part: 'results',
			icon: 'bi:bar-chart',
			title: 'Results'
		},
		// {
		// 	part: 'present',
		// 	icon: 'ci:star',
		// 	title: 'Present Moment'
		// },
		{
			part: 'comments-and-questions',
			title: '🙏 Thank you'
		}
	];
	const progressBarItems: ProgressBarItem[] = content.filter(
		(item): item is ProgressBarItem => item.icon !== undefined
	);
	// svelte-ignore state_referenced_locally
	const thisContent = !hideProgressBar
		? progressBarItems.findIndex((item) => item.part === part)
		: content.findIndex((item) => item.part === part);

	// TBD: should no longer be necessary after swichting to iconify/icon?
	// Tailwind safelist: border-primary border-primary-container border-secondary border-secondary-container border-accent border-accent-container border-warning border-warning-container border-error border-error-container border-success border-success-container border border-info border-info-container border-neutral border-neutral-container
</script>

{#snippet progressBar()}
	<div class="flex w-full items-center gap-4 px-10">
		{#each progressBarItems as item, index (index)}
			<div class="flex items-center gap-4 {index < progressBarItems.length - 1 ? 'grow' : ''}">
				<a href={'#' + item.part} aria-label={item.title}>
					<div
						class="border-{color} shadow-base-shadow flex h-20 w-20 flex-shrink-0 items-center justify-center rounded-full border-4 bg-transparent shadow-lg"
					>
						<Icon
							class="text-{color} {index < thisContent + 1 ? '' : 'opacity-20'}"
							icon={item.icon}
						/>
					</div>
				</a>
				{#if index < progressBarItems.length - 1}
					<div class="bg-{color} shadow-{color} h-2 grow rounded shadow-lg"></div>
				{/if}
			</div>
		{/each}
	</div>
{/snippet}

<section
	id={!section ? part : part + '-' + section}
	data-background-color={coloring ? coloring.background : ''}
	class="r-stretch"
>
	<!-- style: directive (not style="...") so it only sets `color` and does not clobber the width/height Reveal.js sets imperatively on .r-stretch -->
	<div class="r-stretch" style:color={coloring ? coloring.text : 'var(--color-base-content)'}>
		<div
			class="relative flex h-full w-full flex-col gap-1 {debug
				? 'border-4 border-orange-400'
				: ''} p-3"
		>
			{#if thisContent >= 0 || title}
				<div
					class="relative {hideProgressBar
						? 'mr-[600px]'
						: ''} h-[100px] flex-shrink-0 text-7xl {debug ? 'border-4 border-blue-800' : ''} p-1"
				>
					<div class="text-{color} text-left font-bold">
						{title || content.find((item) => item.part === part)?.title}
					</div>
				</div>
				{#if !hideProgressBar && thisContent >= 0}
					<div
						class="absolute right-0 h-[100px] w-[600px] {debug ? 'border-4 border-red-400' : ''}"
					>
						{@render progressBar()}
					</div>
				{/if}
			{:else if header}
				<div
					class="relative h-[100px] w-full flex-shrink-0 text-7xl text-{color} text-left font-bold {debug
						? 'border-4 border-blue-800'
						: ''} p-1"
				>
					{@render header()}
				</div>
			{/if}

			<div
				// class="relative flex min-h-0 grow flex-col items-center justify-center {debug
				// 	? 'border-4 border-green-400'
				// 	: ''}"
				// class=" {debug ? 'border-4 border-green-400' : ''}"
				// class="relative mt-[100px] flex grow flex-col items-center {debug
				class="flex min-h-0 flex-1 flex-col justify-center {debug
					? 'border-4 border-green-400'
					: ''}"
			>
				{@render children?.()}
			</div>
		</div>
		{#if footerLeft}
			<div class="absolute bottom-0 left-0 mr-20 p-2">
				{@render footerLeft?.()}
			</div>
		{:else if footerRight}
			<div class="absolute right-0 bottom-0 mr-20 p-2">
				{@render footerRight?.()}
			</div>
		{/if}
		<!-- {#if part}
			<span class="font-bold">{part}</span>
			{/if}
			{#if section}
			<span class="font-bold"> - {section}</span>
			{/if} -->
	</div>
</section>
