<script lang="ts">
	import Icon from '@iconify/svelte';
	import { flip } from 'svelte/animate';

	import { Action } from '$lib/accessHandler';
	import type { SocketIO } from '$lib/socketio.svelte';
	import type { TextExtended } from '$lib/types';

	import Book from './Book.svelte';
	import CardOverlay from './CardOverlay.svelte';
	import {
		isLiteratureCategory,
		literatureEntriesSelection,
		parseLiteratureContent
	} from './literature';
	import NameInput from './NameInput.svelte';

	let { socketio, literatureId }: { socketio?: SocketIO<TextExtended>; literatureId: string } =
		$props();

	const linkOrder = (text: TextExtended) =>
		socketio?.hierarchies[text.id]?.find((hierarchy) => hierarchy.parent_id === literatureId)
			?.order ?? Number.MAX_SAFE_INTEGER;
	const readBook = (text?: TextExtended) =>
		text?.category === 'book' ? parseLiteratureContent(text.content, 'book') : undefined;
	const readSpotify = (text?: TextExtended) =>
		text?.category === 'spotify' ? parseLiteratureContent(text.content, 'spotify') : undefined;
	// Stored Spotify links are embed links: https://open.spotify.com/embed/<kind>/<id>
	const spotifyName = (link: string) => `Spotify ${link.split('/')[4] ?? ''}`.trim();

	// Direct children of the literature Text (linked selection created by the page), in link order:
	let entries = $derived(
		(socketio?.getSelectedEntities(literatureEntriesSelection) ?? []).toSorted(
			(first, second) => linkOrder(first) - linkOrder(second)
		)
	);
	// Comments are the grandchildren: Text children of an entry, newest first as received.
	let commentsByEntry = $derived.by(() => {
		const comments = new Map<string, TextExtended[]>(entries.map((entry) => [entry.id, []]));
		for (const text of socketio?.entities ?? []) {
			if (text.category !== 'comment') continue;
			for (const hierarchy of socketio?.hierarchies[text.id] ?? []) {
				comments.get(hierarchy.parent_id)?.push(text);
			}
		}
		return comments;
	});
	let visibleModal = $state('');
	let entryInModal = $derived(entries.find((entry) => entry.id === visibleModal));
	let bookInModal = $derived(readBook(entryInModal));
	let spotifyInModal = $derived(readSpotify(entryInModal));
	let entryComments = $derived(commentsByEntry.get(visibleModal) ?? []);
	let comment = $state('');
	let sharerName = $state('');
	const commentInputId = $props.id();

	const submitComment = () => {
		const pending = socketio?.pendingEntities[0];
		if (!socketio || !pending || !entryInModal || !comment.trim()) return;
		pending.content = comment.trim();
		pending.category = 'comment';
		pending.confidential = sharerName.trim() || 'Anonymous';
		socketio.addPendingAccessPolicy(pending.id, { public: true, action: Action.READ });
		socketio.submitEntity(pending, entryInModal.id, true);
		socketio.createPending();
		comment = '';
	};
</script>

<div
	class="grid h-full w-full grid-cols-5 items-center justify-center justify-items-center gap-x-6 gap-y-10 overflow-auto p-10"
>
	{#if !socketio}
		<div class="label text-error col-span-5 text-3xl">
			<span class="icon-[svg-spinners--12-dots-scale-rotate] size-8"></span>connecting ...
		</div>
	{:else if entries.length === 0}
		<div class="col-span-5 text-3xl">No literature has been added yet.</div>
	{/if}
	{#each entries as entry (entry.id)}
		{@const commentCount = commentsByEntry.get(entry.id)?.length ?? 0}
		{@const book = readBook(entry)}
		{@const spotify = readSpotify(entry)}
		{#if book}
			<Book
				book={{ id: entry.id, ...book, image: book.image || '#' }}
				{commentCount}
				bind:showModal={visibleModal}
			/>
		{:else if spotify}
			<div class="indicator">
				<button
					type="button"
					class="indicator-item badge badge-accent h-9 min-w-9 gap-1 rounded-full text-xl shadow-sm"
					aria-label={`${commentCount} ${commentCount === 1 ? 'comment' : 'comments'} on ${spotifyName(spotify.link)}`}
					onclick={() => (visibleModal = entry.id)}
				>
					<Icon icon="fa7-regular:comments" class="size-5 shrink-0" />{commentCount}
				</button>
				<div class="shadow-base-shadow h-90 w-65 overflow-hidden rounded-3xl shadow-lg">
					<iframe
						class="h-full w-full"
						title={spotifyName(spotify.link)}
						src={spotify.link}
						frameBorder="0"
						allowfullscreen={false}
						allow="autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture"
						loading="lazy"
					></iframe>
				</div>
			</div>
		{:else if isLiteratureCategory(entry.category)}
			<div
				class="bg-error-container text-error-container-content shadow-base-shadow flex h-90 w-65 flex-col items-center justify-center gap-4 rounded-3xl p-6 text-center text-2xl shadow-lg"
			>
				<Icon icon="tabler:alert-triangle" class="size-12" />
				This {entry.category} entry could not be read.
			</div>
		{/if}
	{/each}
	<!-- <button
		class="btn btn-secondary-container shadow-base-shadow flex h-90 w-65 items-center justify-center rounded-3xl align-middle shadow-lg"
	>
		<Icon icon="akar-icons:plus" class="size-30" />
	</button> -->
</div>

<div
	class="fixed top-1/2 left-1/2 z-50 max-h-4/5 w-3/4 -translate-x-1/2 -translate-y-1/2 overflow-y-auto"
>
	<CardOverlay
		class="bg-primary-container text-primary-container-content rounded-3xl"
		bind:hidden={
			() => visibleModal === '',
			(hidden) => {
				if (hidden) visibleModal = '';
			}
		}
	>
		{#snippet header()}
			{#if bookInModal}
				<div class="text-5xl font-bold">{bookInModal.title}</div>
				<br />
				<div class="flex items-center justify-center gap-2 text-center">
					<Icon icon="fa-solid:pen-fancy" class="size-4 shrink-0" />
					<div class="text-3xl font-bold">{bookInModal.author}</div>
				</div>
			{:else if spotifyInModal}
				<div class="flex items-center justify-center gap-4 text-5xl font-bold capitalize">
					<Icon icon="mdi:spotify" class="size-12 shrink-0" />{spotifyName(spotifyInModal.link)}
				</div>
			{/if}
		{/snippet}
		<dl class="text-left text-3xl">
			<dt class="inline-flex items-center gap-2 whitespace-nowrap">
				<Icon icon="fa7-regular:comments" /> Comments:
			</dt>
			<dd>
				<div class="max-h-[600px] w-full overflow-y-auto">
					{#each entryComments as answer, index (answer.id)}
						<div animate:flip={{ duration: 300 }} class="chat chat-receiver w-full">
							<div
								class="chat-bubble w-[90%]! max-w-none! text-left text-3xl text-wrap break-words {index %
								2
									? 'chat-bubble-accent'
									: 'chat-bubble-primary'}"
							>
								<dl>
									<dt class="italic">{answer.confidential || 'Anonymous'}:</dt>
									<dd>{answer.content}</dd>
								</dl>
								<div class="label text-right">
									{answer.creation_date
										? new Date(answer.creation_date).toLocaleString(undefined, {
												dateStyle: 'short',
												timeStyle: 'short'
											})
										: 'Thanks for your contribution 🙏'}
								</div>
							</div>
						</div>
					{/each}
				</div>
				<div class="text-left">
					{#if socketio?.pendingEntities[0]}
						<form
							class="mt-4 grid w-[90%] min-w-0 gap-4 text-left"
							onsubmit={(event) => {
								event.preventDefault();
								submitComment();
							}}
						>
							<NameInput bind:name={sharerName} />
							<div class="textarea-filled textarea-base-content w-full">
								<textarea
									class="textarea min-h-32"
									placeholder=""
									id={commentInputId}
									required
									bind:value={comment}
									onkeydown={(event) => {
										if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
											event.preventDefault();
											submitComment();
										}
									}}></textarea>
								<label class="textarea-filled-label text-xl" for={commentInputId}>
									What's your take on this{entryInModal?.category === 'book' ? ' book' : ''}?
								</label>
							</div>
							<div class="-mt-3 text-right">
								<button
									type="submit"
									class="btn btn-primary-container btn-gradient btn-sm shadow-outline rounded-full shadow-sm"
									disabled={!comment.trim()}
								>
									<Icon icon="tabler:send" class="size-5" />Send
								</button>
							</div>
						</form>
					{:else}
						<div class="label text-error">
							<span class="icon-[svg-spinners--12-dots-scale-rotate] size-6"></span>connecting ...
						</div>
					{/if}
				</div>
			</dd>
		</dl>
		{#if bookInModal?.alt}
			<dl class="text-left text-3xl">
				<dt class="inline-flex items-center gap-2 whitespace-nowrap">
					<Icon icon="si:quote-line" /> Reference:
				</dt>
				<dd>{bookInModal.alt}</dd>
			</dl>
		{/if}
		<dl class="text-left text-3xl">
			<dt class="inline-flex items-center gap-2 whitespace-nowrap">
				<Icon icon="akar-icons:link-chain" />Source:
			</dt>
			<dd>
				<a
					class="link link-animated break-all whitespace-normal"
					href={(bookInModal ?? spotifyInModal)?.link}
					target="_blank"
					rel="noopener noreferrer">{(bookInModal ?? spotifyInModal)?.link}</a
				>
			</dd>
		</dl>
	</CardOverlay>
</div>

<div class="col-span-12 mr-20 text-right text-xl">
	By entering your text here, you agree to the <a
		href="#terms-and-conditions"
		class="link link-animated">terms and conditions</a
	>.
</div>
