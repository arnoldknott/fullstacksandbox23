<script lang="ts">
	import { enhance } from '$app/forms';
	import { page } from '$app/state';

	import LoginOutButton from '../../../../LoginOutButton.svelte';
	import { literatureCategories, type LiteratureCategory } from '../literature';
	import type { ActionData, PageData } from './$types';

	let { data, form }: { data: PageData; form: ActionData } = $props();
	let submitting = $state(false);
	let category = $state<LiteratureCategory>('book');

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
				return async ({ update }) => {
					await update();
					submitting = false;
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
						: 'Entries as a JavaScript array, for example copied from the hard-coded data'}
				</span>
				<textarea
					class="textarea min-h-80 font-mono"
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
</main>
