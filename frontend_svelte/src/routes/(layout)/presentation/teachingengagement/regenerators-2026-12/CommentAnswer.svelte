<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		children,
		name,
		// date,
		votes = $bindable(0),
		noVotes = false,
		index
	}: {
		children: Snippet;
		name?: string; // date: Date | undefined;
		votes?: number;
		noVotes?: boolean;
		index: number;
	} = $props();

	let voted = $state(false);
</script>

<div class="indicator mt-5 w-full">
	{#if !noVotes}
		<span
			class="indicator-item badge badge-neutral mr-12 h-9 w-9 rounded-full text-xl shadow-sm"
			aria-label={voted ? 'Vote down' : 'Vote up'}
		>
			<button
				class="btn btn-gradient btn-circle btn-neutral-container"
				onclick={() => {
					voted = !voted;
					votes += voted ? 1 : -1;
				}}
			>
				{voted ? '-1' : '+1'}
			</button>
		</span>
		{#if votes > 0}
			<span
				class="indicator-item badge badge-neutral h-9 w-9 rounded-full text-xl shadow-sm"
				aria-label={`${votes} ${votes === 1 ? 'vote' : 'votes'}`}
			>
				{votes}
			</span>
		{/if}
	{/if}
	<div class="chat chat-receiver w-full">
		<div
			class="chat-bubble w-full! max-w-full! text-left text-wrap break-words {index % 2
				? 'chat-bubble-accent'
				: 'chat-bubble-primary'}"
		>
			<dl class="{name ? 'ml-2!' : '-ml-2!'} text-3xl">
				{#if name}
					<dt class="max-sm:label mb-2 font-semibold italic md:text-4xl">{name || 'Anonymous'}:</dt>
				{/if}
				<dd class="max-sm:text-sm">{@render children()}</dd>
			</dl>
			<!-- <div class="label text-right">
			{date
				? new Date(date).toLocaleString(undefined, {
						dateStyle: 'short',
						timeStyle: 'short'
					})
				: 'Thanks for your contribution 🙏'}
		</div> -->
		</div>
	</div>
</div>
