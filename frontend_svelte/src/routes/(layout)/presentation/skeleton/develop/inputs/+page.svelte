<script lang="ts">
	import { enhance } from '$app/forms';
	import { invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import { initAccordion } from '$lib/userInterface';

	import LoginOutButton from '../../../../LoginOutButton.svelte';
	import { literatureCategories, type LiteratureCategory } from '../literature';
	import type { ActionData, PageData } from './$types';

	let { data, form }: { data: PageData; form: ActionData } = $props();
	let submitting = $state(false);
	let category = $state<LiteratureCategory>('book');
	let showExisting = $state<Record<LiteratureCategory, boolean>>({ book: true, spotify: true });

	const categoryLabels: Record<LiteratureCategory, string> = { book: 'Book', spotify: 'Spotify' };

	const placeholders: Record<LiteratureCategory, string> = {
		book: `[
	{
		title: '',
		author: '',
		link: '',
		image: '',
		alt: ''
	}
]`,
		spotify: `[
	'https://open.spotify.com/embed/episode/...',
	'https://open.spotify.com/embed/track/...'
]`
	};
</script>

<main class="mx-auto flex min-h-dvh w-full max-w-2xl flex-col gap-4 p-4">
	<header class="flex items-center justify-between gap-2">
		<a class="link link-primary" href={data.presentationUrl}>Back to the presentation</a>
		<LoginOutButton loggedIn={page.data.session?.loggedIn ?? false} targetUrl={page.url.pathname} />
	</header>
	<h1 class="title-large">Import literature</h1>

	{#if !data.literatureText}
		<p class="alert alert-error">This presentation has no Text labeled "literature".</p>
	{:else if !data.microsoftSession}
		<p class="alert alert-warning">Log in with Microsoft to import literature.</p>
	{:else}
		<form
			method="POST"
			class="flex flex-col gap-4"
			use:enhance={() => {
				submitting = true;
				return async ({ result, update }) => {
					try {
						await update();
						if (result.type === 'failure' && result.data?.created) await invalidateAll();
					} finally {
						submitting = false;
					}
				};
			}}
		>
			<label class="flex flex-col gap-1">
				<span class="label-text">Category</span>
				<select class="select" name="category" bind:value={category}>
					{#each literatureCategories as category (category)}
						<option value={category}>{category}</option>
					{/each}
				</select>
			</label>
			<label class="flex flex-col gap-1">
				<span class="label-text">
					{category === 'spotify'
						? 'Spotify links as a JavaScript array of strings (share or embed links)'
						: 'Book entries as a JavaScript array of objects'}
				</span>
				<textarea
					class="textarea shadow-shadow min-h-80 font-mono shadow-inner"
					name="entries"
					placeholder={placeholders[category]}
					spellcheck="false"
					required></textarea>
			</label>
			<button class="btn btn-primary" type="submit" disabled={submitting}>
				{submitting ? 'Importing ...' : 'Import'}
			</button>
		</form>
	{/if}

	{#if form}
		<section
			class="alert {form.error ? 'alert-error' : 'alert-success'} flex flex-col items-start gap-1"
			aria-live="polite"
		>
			{#if form.created !== undefined}
				<p>Created: {form.created}, skipped (already imported): {form.skipped}</p>
			{/if}
			{#if form.error}<p>{form.error}</p>{/if}
			{#if form.problems?.length}
				<ul class="list-inside list-disc">
					{#each form.problems as problem, index (index)}
						<li>{problem}</li>
					{/each}
				</ul>
			{/if}
		</section>
	{/if}

	{#if data.existing && data.invalid}
		<div class="accordion accordion-bordered" {@attach initAccordion}>
			<div class="accordion-item">
				<div
					class="bg-neutral-container text-neutral-container-content flex flex-wrap items-center"
				>
					<button
						id="existing-literature-toggle"
						type="button"
						class="accordion-toggle inline-flex w-auto flex-1 items-center gap-x-4 text-start text-inherit"
						aria-controls="existing-literature-collapse"
						aria-expanded="false"
					>
						<span
							class="icon-[tabler--chevron-right] accordion-item-active:rotate-90 size-5 shrink-0 transition-transform duration-300 rtl:rotate-180"
							aria-hidden="true"
						></span>
						Existing
					</button>
					<fieldset class="flex flex-wrap gap-3 px-4 py-2">
						<legend class="sr-only">Categories to show</legend>
						{#each literatureCategories as existingCategory (existingCategory)}
							<label class="flex items-center gap-2">
								<input
									type="checkbox"
									class="checkbox"
									bind:checked={showExisting[existingCategory]}
								/>
								{categoryLabels[existingCategory]}
							</label>
						{/each}
					</fieldset>
				</div>
				<div
					id="existing-literature-collapse"
					class="accordion-content bg-neutral text-neutral-content hidden w-full overflow-hidden transition-[height] duration-300"
					aria-labelledby="existing-literature-toggle"
					role="region"
				>
					<div class="flex flex-col gap-3 p-4">
						{#each literatureCategories as existingCategory (existingCategory)}
							{#if showExisting[existingCategory]}
								<label class="flex flex-col gap-1">
									<span class="label-text text-inherit"
										>{categoryLabels[existingCategory]} entries</span
									>
									<textarea
										class="textarea shadow-shadow min-h-72 font-mono shadow-inner"
										value={JSON.stringify(data.existing[existingCategory], null, 2)}
										readonly
										spellcheck="false"></textarea>
								</label>
								{#if data.invalid[existingCategory]}
									<p class="alert alert-warning">
										Saved entries omitted because they could not be imported:
										{data.invalid[existingCategory]}.
									</p>
								{/if}
							{/if}
						{/each}
					</div>
				</div>
			</div>
		</div>
	{/if}
</main>
