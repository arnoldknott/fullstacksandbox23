<script lang="ts">
	import Icon from '@iconify/svelte';

	import { isKebabCase } from '$lib/entities';

	// `category`: null follows `inherited`; any string, including '', overrides it.
	let {
		category = $bindable(null),
		inherited = null,
		disabled = false,
		name = '',
		alwaysEditing = false,
		placeholder
	}: {
		category?: string | null;
		inherited?: string | null;
		disabled?: boolean;
		name?: string;
		// Shows the input permanently and writes every keystroke to `category`:
		alwaysEditing?: boolean;
		placeholder?: string;
	} = $props();

	let editing = $state(false);
	let draft = $state('');
	let cancelled = false;

	const effective = $derived(category ?? inherited ?? '');
	const invalid = $derived(effective !== '' && !isKebabCase(effective));
	const forWhat = $derived(name ? ` for ${name}` : '');
	const text = $derived(effective || 'Add category');

	const startEditing = () => {
		draft = effective;
		cancelled = false;
		editing = true;
	};

	const save = () => {
		if (!editing) return;
		editing = false;
		if (cancelled || draft === effective) return;
		category = draft;
	};

	const focus = (node: HTMLInputElement) => {
		node.focus();
		node.select();
	};
</script>

{#snippet editor(value: string, hint: string)}
	{@const draftInvalid = value !== '' && !isKebabCase(value)}
	<label
		class="badge label badge-outline badge-lg rounded-full shadow-inner {draftInvalid
			? 'badge-error'
			: 'badge-secondary-container'}"
	>
		<Icon icon="tabler:cube" class="size-4 shrink-0" />
		{#if alwaysEditing}
			<input
				class="min-w-0 border-0 bg-transparent p-0 text-inherit outline-none focus:ring-0"
				size={Math.max(value.length, hint.length, 8)}
				placeholder={hint}
				aria-label={`Category${forWhat}`}
				aria-invalid={draftInvalid}
				{disabled}
				bind:value={() => category ?? '', (next) => (category = next)}
			/>
		{:else}
			<input
				class="min-w-0 border-0 bg-transparent p-0 text-inherit outline-none focus:ring-0"
				size={Math.max(value.length, hint.length, 8)}
				placeholder={hint}
				aria-label={`Category${forWhat}`}
				aria-invalid={draftInvalid}
				bind:value={draft}
				{@attach focus}
				onkeydown={(event) => {
					if (event.key === 'Enter') {
						event.preventDefault();
						save();
					} else if (event.key === 'Escape') {
						event.preventDefault();
						cancelled = true;
						save();
					}
				}}
				onblur={save}
			/>
		{/if}
	</label>
{/snippet}

{#if alwaysEditing}
	{@render editor(category ?? '', placeholder ?? 'Add category')}
{:else if editing}
	{@render editor(draft, placeholder ?? inherited ?? 'category')}
{:else}
	<button
		type="button"
		class="badge label badge-lg shadow-outline rounded-full shadow-inner {invalid
			? 'badge-error'
			: effective
				? 'badge-secondary-container'
				: 'badge-secondary-container badge-outline border-dashed'}"
		title={invalid ? 'Use lowercase letters, digits and hyphens' : undefined}
		aria-label={`Edit category${forWhat}: ${text}${invalid ? ' (invalid)' : ''}`}
		{disabled}
		onclick={startEditing}
	>
		<Icon icon={effective ? 'tabler:cube' : 'tabler:cube-plus'} class="size-4" />
		<span class:italic={!effective}>{text}</span>
	</button>
{/if}
