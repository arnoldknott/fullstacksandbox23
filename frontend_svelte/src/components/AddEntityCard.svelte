<script lang="ts" generics="T extends AnyEntityExtended">
	import type { Snippet } from 'svelte';
	import { slide } from 'svelte/transition';

	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import Card from '$components/Card.svelte';
	import { AccessHandler, Action } from '$lib/accessHandler';
	import { EntityType, isKebabCase } from '$lib/entities';
	import type { EntityContainer } from '$lib/entityContainer.svelte';
	import type { SocketIO } from '$lib/socketio.svelte';
	import { StagedFiles } from '$lib/stagedFiles.svelte';
	import type { AccessShareOption, AnyEntityExtended, FileExtended, Hierarchy } from '$lib/types';

	let {
		socketio,
		entityType,
		entityId,
		parentId,
		labelPending = $bindable(''),
		inheritPending = $bindable(false),
		hidden = $bindable(false),
		title,
		beforeSubmit,
		form
	}: {
		socketio: SocketIO<T>;
		entityType: EntityType;
		// Without entityId the card edits the pending (new) entity:
		entityId?: string;
		parentId?: string;
		labelPending?: string;
		inheritPending?: boolean;
		hidden?: boolean;
		title?: (entity: T) => string | undefined;
		beforeSubmit?: (entity: T) => void;
		// Files additionally receive their staged local files:
		form: Snippet<[T, AccessShareOption[], StagedFiles | undefined]>;
	} = $props();

	let isNew = $derived(entityId === undefined);
	let canDelete = $derived(
		entityId !== undefined && socketio?.accessRights[entityId] === Action.OWN
	);
	let staged = $derived(
		entityType === EntityType.FILE
			? new StagedFiles(socketio as unknown as EntityContainer<FileExtended>, entityId)
			: undefined
	);
	// Staged files have pending entities of their own beside the common pending File:
	let entity = $derived(
		isNew
			? socketio?.pendingEntities.find(
					(pending) => !staged?.items.some((item) => item.id === pending.id)
				)
			: socketio?.entities.find((candidate) => candidate.id === entityId)
	);
	let shareOptions: AccessShareOption[] = $derived(
		entity
			? AccessHandler.createShareOptions(socketio.identities, socketio.accessPolicies[entity.id]) ||
					[]
			: []
	);
	let bulk = $derived(entityType !== EntityType.PRESENTATION && entityType !== EntityType.FILE);
	let validationError = $state('');
	let uploading = $state(false);

	const validationMessage = (categories: (string | null | undefined)[], label?: string) => {
		if (categories.some((category) => category && !isKebabCase(category))) {
			return 'Category must contain only lowercase letters, digits and hyphens.';
		}
		if (label !== undefined && !isKebabCase(label)) {
			return 'Label must contain only lowercase letters, digits and hyphens.';
		}
		return '';
	};

	// Common connections and those of the single file, all ending at the single file's id:
	const pendingLinksOf = (common: string, single: string): Hierarchy[] => {
		const ownEnd = (id: string) => (id === common ? single : id);
		const unique = new Map<string, Hierarchy>();
		for (const link of [common, single].flatMap(
			(pendingId) => socketio.hierarchies[pendingId] ?? []
		)) {
			const parent_id = ownEnd(link.parent_id);
			const child_id = ownEnd(link.child_id);
			// The upload itself creates the link to the parent of the card:
			if (child_id === single && parent_id === parentId) continue;
			unique.set(`${parent_id}:${child_id}`, { ...link, parent_id, child_id });
		}
		return [...unique.values()].sort(
			(first, second) => (first.order ?? Infinity) - (second.order ?? Infinity)
		);
	};

	const submitFiles = async (file: FileExtended, files: StagedFiles) => {
		validationError = '';
		const items = isNew ? files.items.filter((item) => item.file) : files.items;
		if (isNew && items.length === 0) {
			validationError = 'Add at least one file.';
			return;
		}
		if (items.some((item) => item.name.trim().length === 0)) {
			validationError = 'File name is required.';
			return;
		}
		const label = isNew && parentId ? labelPending || undefined : undefined;
		validationError = validationMessage(
			[file.category, ...items.map((item) => item.category)],
			label
		);
		if (validationError) return;
		if (label !== undefined && items.length > 1) {
			validationError = 'Create one resource at a time when assigning a parent-specific label.';
			return;
		}
		if (file.category === '') file.category = null;
		beforeSubmit?.(entity as T);
		uploading = true;
		try {
			if (!isNew) {
				socketio.submitEntity(entity as T);
				if (items[0]?.file && !(await files.replace(items[0]))) {
					validationError = 'The file content could not be replaced.';
				}
				return;
			}
			const inherit = parentId ? inheritPending : false;
			const pendingPolicies = socketio.accessPolicies[file.id] ?? [];
			const results = await Promise.all(
				items.map((item) =>
					// The File, its access and its links are stored together, all or nothing:
					files.create(item, {
						category: file.category,
						language: file.language,
						parentId,
						inherit,
						label,
						accessPolicies: item
							.accessPolicies(pendingPolicies)
							.map((policy) => ({ ...policy, resource_id: item.id })),
						hierarchies: pendingLinksOf(file.id, item.id)
					})
				)
			);
			if (results.some((created) => !created)) {
				validationError = 'Some files could not be uploaded. Retry or remove them.';
				return;
			}
			socketio.deleteEntity(file.id);
			delete socketio.accessPolicies[file.id];
			delete socketio.hierarchies[file.id];
			socketio.createPending();
			labelPending = '';
			hidden = true;
		} finally {
			uploading = false;
		}
	};

	const submit = () => {
		if (!entity) return;
		if (staged) {
			submitFiles(entity as FileExtended, staged);
			return;
		}
		validationError = '';
		const targets = isNew && bulk ? [...socketio.pendingEntities] : [entity];
		const hasCategory = entityType === EntityType.TEXT || entityType === EntityType.NUMBER;
		const label = isNew && parentId ? labelPending || undefined : undefined;
		validationError = validationMessage(
			hasCategory
				? targets.map((target) => ('category' in target ? target.category : undefined))
				: [],
			label
		);
		if (validationError) return;
		if (label !== undefined && targets.length > 1) {
			validationError = 'Create one resource at a time when assigning a parent-specific label.';
			return;
		}
		if (hasCategory) {
			for (const target of targets) {
				if ('category' in target && target.category === '') target.category = null;
			}
		}
		beforeSubmit?.(entity);
		if (!isNew) {
			socketio.submitEntity(entity);
			return;
		}
		const inherit = parentId ? inheritPending : false;
		if (label !== undefined) socketio.submitEntity(entity, parentId, inherit, label);
		else if (bulk) socketio.submitBulk(parentId, inherit);
		else socketio.submitEntity(entity, parentId, inherit);
		// Bulk and explicit submits do not refill the pending entities:
		socketio.createPending();
		labelPending = '';
		hidden = true;
	};

	const remove = () => {
		if (!entity || !canDelete) return;
		socketio.deleteEntity(entity.id);
		goto(resolve(`/(layout)/${entityType}/(protected)/setup`));
	};
</script>

{#if entity}
	<Card
		id={entity.id}
		title={title?.(entity) || (isNew ? `New ${entityType}s` : entity.id)}
		closeButton={isNew}
		bind:hidden
	>
		{@render form(entity, shareOptions, staged)}
		{#snippet footer()}
			{#if validationError}
				<p class="label text-error mb-2" role="alert">{validationError}</p>
			{/if}
			<div class="ml-5 flex flex-row justify-end gap-4">
				{#if isNew}
					<button
						class="btn btn-secondary-container btn-gradient shadow-outline rounded-full shadow"
						aria-label="Cancel"
						onclick={() => {
							hidden = true;
						}}><span class="icon-[tabler--x] size-5"></span>Cancel</button
					>
				{:else if canDelete}
					<button
						class="btn btn-error-container btn-gradient bg-error-container/70 shadow-outline rounded-full shadow"
						aria-label="Delete"
						onclick={remove}><span class="icon-[tabler--trash] size-5"></span>Delete</button
					>
				{/if}
				<button
					class="btn btn-primary-container btn-gradient shadow-outline rounded-full shadow"
					aria-label={`Save ${entityType}`}
					disabled={uploading}
					onclick={submit}><span class="icon-[tabler--send-2] size-5"></span>Save</button
				>
			</div>
		{/snippet}
	</Card>
{:else if !hidden}
	<div class="label text-error" transition:slide={{ duration: 600 }}>
		No {entityType} data available.
	</div>
{/if}
