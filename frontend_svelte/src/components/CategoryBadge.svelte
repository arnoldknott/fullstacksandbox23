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
		placeholder,
		size = 'large'
	}: {
		category?: string | null;
		inherited?: string | null;
		disabled?: boolean;
		name?: string;
		// Shows the input permanently and writes every keystroke to `category`:
		alwaysEditing?: boolean;
		placeholder?: string;
		size?: 'small' | 'medium' | 'large';
	} = $props();

	const sizes = {
		small: { badge: 'badge-sm', icon: 'size-3' },
		medium: { badge: 'badge-md', icon: 'size-3.5' },
		large: { badge: 'badge-lg', icon: 'size-4' }
	};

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
		class="badge label badge-outline {sizes[size].badge} rounded-full shadow-inner {draftInvalid
			? 'badge-error'
			: 'badge-secondary-container'}"
	>
		<Icon icon="tabler:cube" class="{sizes[size].icon} shrink-0" />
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
		class="badge label {sizes[size]
			.badge} shadow-outline max-w-full rounded-full shadow-inner {invalid
			? 'badge-error'
			: effective
				? 'badge-secondary-container'
				: 'badge-secondary-container badge-outline border-dashed'}"
		title={invalid ? 'Use lowercase letters, digits and hyphens' : undefined}
		aria-label={`Edit category${forWhat}: ${text}${invalid ? ' (invalid)' : ''}`}
		{disabled}
		onclick={startEditing}
	>
		<Icon
			icon={effective ? 'tabler:cube' : 'tabler:cube-plus'}
			class="{sizes[size].icon} shrink-0"
		/>
		<span class="min-w-0 truncate" class:italic={!effective}>{text}</span>
	</button>
{/if}
