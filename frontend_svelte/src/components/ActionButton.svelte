<script lang="ts" module>
	export type ActionKind =
		| 'preview'
		| 'edit'
		| 'connect'
		| 'disconnect'
		| 'reorder'
		| 'share'
		| 'inherit'
		| 'inherited'
		| 'delete';
	export type ActionPosition = 'single' | 'first' | 'middle' | 'last';
	export type ActionSize = 'small' | 'medium' | 'large';

	export const positionOf = (index: number, count: number): ActionPosition =>
		count === 1 ? 'single' : index === 0 ? 'first' : index === count - 1 ? 'last' : 'middle';
</script>

<script lang="ts">
	import Icon from '@iconify/svelte';
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	// Single source of the action button look; all other attributes pass through to the <button>.
	let {
		kind,
		position = 'single',
		size = 'small',
		class: extraClass = '',
		children,
		...rest
	}: HTMLButtonAttributes & {
		kind: ActionKind;
		position?: ActionPosition;
		size?: ActionSize;
		children?: Snippet;
	} = $props();

	const secondary = 'btn-secondary-container text-secondary-container-content';
	const looks: Record<ActionKind, { label: string; icon: string; color: string }> = {
		preview: { label: 'Preview', icon: 'tabler:eye', color: secondary },
		edit: { label: 'Edit', icon: 'material-symbols:edit-outline-rounded', color: secondary },
		connect: { label: 'Connect', icon: 'fa7-solid:link', color: secondary },
		disconnect: { label: 'Disconnect', icon: 'fa7-solid:unlink', color: secondary },
		reorder: { label: 'Drag to re-order', icon: 'tabler:grip-horizontal', color: secondary },
		share: { label: 'Share with', icon: 'tabler:heart-handshake', color: secondary },
		inherit: { label: 'Inherit access', icon: 'fmicon:copy-outline', color: secondary },
		inherited: { label: 'Stop inheriting access', icon: 'fmicon:copy-success', color: secondary },
		delete: {
			label: 'Delete',
			icon: 'tabler:trash',
			color:
				'btn-error-container bg-error-container/70 hover:bg-error-container/50 focus:bg-error-container/50 text-error-container-content border-0'
		}
	};
	const rounded: Record<ActionPosition, string> = {
		single: 'rounded-full',
		first: 'rounded-l-full',
		middle: 'rounded-none',
		last: 'rounded-r-full'
	};

	const sizes: Record<ActionSize, { button: string; icon: string }> = {
		small: { button: 'btn-sm', icon: 'size-4' },
		medium: { button: 'btn-md', icon: 'size-5' },
		large: { button: 'btn-lg', icon: 'size-6' }
	};

	const look = $derived(looks[kind]);
	// A lone icon button is square, so rounded-full makes it a circle:
	const circle = $derived(position === 'single' && !children ? 'btn-circle' : '');
</script>

<button
	type="button"
	aria-label={look.label}
	{...rest}
	class="btn btn-gradient {sizes[size]
		.button} join-item shadow-outline shadow-sm {look.color} {rounded[
		position
	]} {circle} {extraClass}"
>
	<Icon icon={look.icon} class={sizes[size].icon} />
	{@render children?.()}
</button>
