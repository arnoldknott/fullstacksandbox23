<script lang="ts">
	import type { User as MicrosoftUser } from '@microsoft/microsoft-graph-types';
	import { onDestroy, onMount } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { crossfade } from 'svelte/transition';

	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import Card from '$components/Card.svelte';
	import Display from '$components/Display.svelte';
	import Heading from '$components/Heading.svelte';
	import JsonData from '$components/JsonData.svelte';
	import Title from '$components/Title.svelte';
	import { IdentityType } from '$lib/accessHandler';
	import { isKebabCase } from '$lib/entities';
	import { SocketIO, type SocketioConnection } from '$lib/socketio.svelte';
	import type { GroupExtended } from '$lib/types';

	import IdBadge from '../../../IdBadge.svelte';
	import IdentityListItem from '../../IdentityListItem.svelte';
	import type { PageData } from './$types';

	// Page related stuff:
	let { data }: { data: PageData } = $props();
	let debug = $state(page.url.searchParams.get('debug') === 'true' ? true : false);

	$effect(() => {
		if (debug) {
			goto(`?debug=true`, { replaceState: true });
		} else {
			goto(`?`, { replaceState: true });
		}
	});

	// Data variables for Ueber-Groups and Groups:
	let editUeberGroup = $state(false);

	// const shortUeberGroupName = () => {
	// 	let shortName = ueberGroup?.name.slice(0, 15) || 'this UeberGroup';
	// 	if (ueberGroup && ueberGroup?.name.length > 15) {
	// 		shortName = shortName + '...';
	// 	}
	// 	return shortName;
	// };

	let socketioUeberGroup: SocketIO<GroupExtended> = $state()!;
	let socketioGroup: SocketIO<GroupExtended> = $state()!;
	let ueberGroup = $derived(
		socketioUeberGroup?.entities.find((group) => group.id === data.thisUeberGroup.id) ??
			data.thisUeberGroup
	);
	let groupKind = $derived(ueberGroup.category === 'ueber-group' ? 'Ueber-Group' : 'Group');
	// let groupsRelation: Relation = $state()!;
	let linkedGroupIds = $derived(new Set(ueberGroup.child_groups?.map((group) => group.id) ?? []));
	let linkedGroups = $derived<GroupExtended[]>(
		(socketioGroup?.entities ?? data.allGroups).filter(
			(group) =>
				group.category === 'group' && group.id !== ueberGroup.id && linkedGroupIds.has(group.id)
		)
	);
	let unlinkedGroups = $derived<GroupExtended[]>(
		(socketioGroup?.entities ?? data.allGroups).filter(
			(group) =>
				group.category === 'group' && group.id !== ueberGroup.id && !linkedGroupIds.has(group.id)
		)
	);
	const [sendGroupCrossfade, receiveGroupCrossfade] = crossfade({ duration: 400 });
	// const [sendIdentityCrossfade, receiveIdentityCrossfade] = crossfade({ duration: 400 });
	let newGroupInherit = $state(true);
	let existingGroupInherit = $state(true);
	let newMultipleGroups = $state(false);
	let labelPending = $state('');
	let creationError = $state('');
	let multipleGroupsSuffixes = $state({ start: 1, end: 2 });
	let newGroupSuffix = $derived(
		newMultipleGroups
			? '_[' + multipleGroupsSuffixes.start + ':' + multipleGroupsSuffixes.end + ']'
			: null
	);
	let newLabelSuffix = $derived(
		newMultipleGroups && labelPending
			? '-[' + multipleGroupsSuffixes.start + ':' + multipleGroupsSuffixes.end + ']'
			: null
	);
	$effect(() => {
		if (multipleGroupsSuffixes.end <= multipleGroupsSuffixes.start) {
			multipleGroupsSuffixes.end = multipleGroupsSuffixes.start + 1;
		}
	});

	// SocketIO for Ueber-Groups and Groups:
	const ueberGroupConnection: SocketioConnection = {
		namespace: '/group',
		sessionId: page.data.session.sessionId
	};

	// Group related stuff:
	const groupConnection: SocketioConnection = {
		namespace: '/group',
		sessionId: page.data.session.sessionId,
		queryParams: {
			'request-access-data': true
		}
	};
	onMount(() => {
		socketioUeberGroup = new SocketIO<GroupExtended>(ueberGroupConnection, {
			snapshot: {
				entities: [data.thisUeberGroup],
				cursor: data.ueberGroupCursor
			},
			deleted: (resourceId) => {
				if (resourceId === data.thisUeberGroup.id)
					goto(resolve('/(layout)/(protected)/identities/all'));
			},
			status: (status) => {
				socketioUeberGroup.handleStatus(status);
				if (
					'success' in status &&
					(status.success === 'linked' ||
						status.success === 'unlinked' ||
						status.success === 'link-updated') &&
					status.parent_id === data.thisUeberGroup.id
				) {
					socketioUeberGroup.client.emit('read', data.thisUeberGroup.id);
				}
			}
		});

		socketioGroup = new SocketIO<GroupExtended>(groupConnection, {
			snapshot: {
				entities: data.allGroups,
				cursor: data.groupCursor
			},
			template: { name: '', description: '', category: 'group' }
		});
		// socketioGroup.createPending();
	});
	onDestroy(() => {
		socketioUeberGroup?.client.disconnect();
		socketioGroup?.client.disconnect();
	});

	// TBD: refactor to use methods of SocketIO!
	const addNewGroup = () => {
		const parentId = ueberGroup?.id;
		const basePendingGroup = socketioGroup?.pendingEntities[0];
		if (!parentId || !basePendingGroup) return;
		creationError = '';
		if (labelPending && !isKebabCase(labelPending)) {
			creationError = 'Label must contain only lowercase letters, digits and hyphens.';
			return;
		}
		const submitGroup = (
			overrides: Partial<GroupExtended>,
			inherit: boolean,
			label: string | undefined
		) => {
			const pendingGroup = socketioGroup.createPending(overrides);
			socketioGroup.submitEntity(pendingGroup, parentId, inherit, label);
		};

		if (newMultipleGroups) {
			for (let s = multipleGroupsSuffixes.start; s <= multipleGroupsSuffixes.end; s++) {
				submitGroup(
					{ ...basePendingGroup, name: `${basePendingGroup.name}_${s}` },
					newGroupInherit,
					labelPending ? `${labelPending}-${s}` : undefined
				);
			}
			socketioGroup.createPending();
		} else {
			socketioGroup.submitEntity(undefined, parentId, newGroupInherit, labelPending || undefined);
		}
		labelPending = '';
	};

	// const linkGroup = (groupId: string) => groupsRelation.link(groupId, existingGroupInherit);

	// const unlinkGroup = (groupId: string) => groupsRelation.unlink(groupId);

	const deleteGroup = (groupId: string) => socketioGroup.deleteEntity(groupId);

	// User related stuff:
	let allOtherMicrosoftUsers = $derived<MicrosoftUser[]>(data.allMicrosoftUsers || []);
	let linkedMicrosoftUsers = $derived<MicrosoftUser[]>(data.linkedMicrosoftUsers || []);
	// TBD: rethink this typing - also loosing the local id here and only leaving the azure_user_id as id.
	// Maybe this could be another Map with user.id (from this app) as key and MicrosoftUser as value?
	type LocalMicrosoftUser = {
		id: string;
		name?: string | null;
		mail?: string | null;
	};
	// Pure derived projection: rebuild from sources on every read.
	// No $effect mutation, so writable-derived consumers (template, JsonData) stay in sync.
	// TBD: get the identity handling into entityContainer and use the identities there.
	// TBD: move the mapping of MicrosoftUsers to Identities into "integrations.ts",
	// that are closely related to apis and make these transforamtions happen server-side!
	// => no unnecessary data from other sources (like Microdoft Graph) reaches client side.
	let linkedIdentities = $derived.by(() => {
		const identities = new SvelteMap<GroupExtended | LocalMicrosoftUser, IdentityType>();
		for (const group of linkedGroups) {
			identities.set(group, IdentityType.GROUP);
		}
		for (const user of linkedMicrosoftUsers) {
			if (user.id) {
				identities.set(
					{
						id: user.id,
						name: user.displayName,
						mail: user.mail
					},
					IdentityType.USER
				);
			}
		}
		return identities;
	});
</script>

<div class="flex flex-row gap-2 pb-4">
	<a href={resolve('/(layout)/(protected)/identities/all')}>
		<button class="btn btn-accent-container btn-gradient shadow-outline rounded-full shadow-sm">
			<span class="icon-[tabler--chevron-left]"></span>
			Back to all identities
		</button>
	</a>
	<div class="mb-2 flex items-center gap-1">
		<label class="label label-text text-base-content" for="debug-switcher">Debug: </label>
		<input id="debug-switcher" type="checkbox" class="switch-neutral switch" bind:checked={debug} />
	</div>
</div>

{#snippet linkedGroupsHeader()}
	<h5 class="title-small md:title lg:title-large text-base-content card-title">
		Groups and Users in {ueberGroup?.name || `this ${groupKind}`}
	</h5>
{/snippet}

{#if ueberGroup}
	<Display>
		{#if !editUeberGroup}
			{ueberGroup.name + ' '}
		{:else}
			<div class="input-filled input-base-content mb-2">
				<input
					type="text"
					placeholder={`Name the ${groupKind}`}
					class="input input-lg shadow-shadow heading-small md:heading lg:heading-large text-center shadow-inner"
					id="name-ueber-group"
					name="name"
					bind:value={ueberGroup.name}
				/>
				<label class="input-filled-label" for="name-ueber-group">Name</label>
			</div>
		{/if}
		<IdBadge id={ueberGroup.id} />
	</Display>
	<div class={debug ? 'grid grid-cols-2 justify-around gap-4 pb-4' : ''}>
		<div class="flex flex-col">
			{#if !editUeberGroup}
				<p class="title text-base-content card-title py-4 text-center">{ueberGroup.description}</p>
			{:else}
				<div class="textarea-filled textarea-base-content w-full">
					<textarea
						class="textarea shadow-shadow shadow-inner"
						placeholder={`Describe the ${groupKind} here.`}
						id="description-ueber-group"
						name="description"
						bind:value={ueberGroup.description}></textarea>
					<label class="textarea-filled-label" for="description-ueber-group"> Description </label>
				</div>
			{/if}
			<div class="flex flex-wrap gap-2 py-4">
				<button
					class="btn btn-success-container btn-gradient shadow-outline rounded-full shadow-sm"
					onclick={() => goto('#add-group')}
					><span class="icon-[fa6-solid--plus]"></span> Add Group</button
				>
				<button
					class="btn btn-success-container btn-gradient shadow-outline rounded-full shadow-sm"
					onclick={() => goto('#add-user')}
					><span class="icon-[fa6-solid--plus]"></span> Add User</button
				>
				{#if !editUeberGroup}
					<button
						class="btn btn-warning-container btn-gradient shadow-outline rounded-full shadow-sm"
						onclick={() => (editUeberGroup = true)}
					>
						<span class="icon-[material-symbols--edit-outline-rounded]"></span> Edit {groupKind}
					</button>
				{:else}
					<button
						class="btn btn-success-container btn-gradient shadow-outline rounded-full shadow-sm"
						onclick={() => {
							editUeberGroup = false;
							socketioUeberGroup.submitEntity(ueberGroup);
						}}
					>
						<span class="icon-[fa6-solid--plus]"></span> Update {groupKind}
					</button>
				{/if}
				{#if data.session?.currentUser?.azure_token_roles?.find((roles) => roles === 'Admin')}
					<button
						class="btn btn-error-container btn-gradient shadow-outline rounded-full shadow-sm"
						aria-label={groupKind === 'Ueber-Group' ? 'Delete Ueber Group' : 'Delete Group'}
						onclick={() => {
							socketioUeberGroup.deleteEntity(ueberGroup.id);
						}}
					>
						<span class="icon-[tabler--trash]"></span> Delete {groupKind}
					</button>
				{/if}
			</div>
		</div>
		{#if debug}
			<JsonData data={ueberGroup} />
		{/if}
	</div>

	<div class={debug ? 'grid grid-cols-2 justify-around gap-4 pb-4' : 'py-4'}>
		<Card id="linked-groups" header={linkedGroupsHeader} extraClasses="shadow-outline shadow-md">
			{#if linkedIdentities?.size > 0}
				<dl class="divider-outline divide-y">
					{#each [...linkedIdentities] as [identity, type] (identity.id)}
						<div
							in:receiveGroupCrossfade={{ key: identity }}
							out:sendGroupCrossfade={{ key: identity }}
						>
							<IdentityListItem
								{identity}
								{type}
								unlink={() => socketioGroup.unlink(identity.id, ueberGroup.id)}
								remove={deleteGroup}
							/>
						</div>
					{/each}
				</dl>
			{:else}
				<div
					class="alert alert-warning bg-warning-container/20 text-warning-container-content/80 label-large text-center"
					role="alert"
				>
					No Groups found for in this {groupKind.toLowerCase()}.
				</div>
			{/if}
		</Card>
		{#if debug}
			<JsonData data={linkedGroups} />
		{/if}
	</div>

	<Heading id="add-group">Add group</Heading>

	{#if debug}
		<div class="grid grid-cols-2">
			<!-- <Title id="socketio-group-entities">SocketIO Group Entities</Title>
			<Title id="socketio-group-pending-entities">SocketIO Group Pending Entities</Title>
			<Title id="socketio-group-access-policies">SocketIO Group Access Policies</Title>
			<Title id="socketio-group-access-rights">SocketIO Group Access Rights</Title> -->
			<Title id="socketio-group-children">SocketIO Group Hierarchies</Title>
			<!-- <JsonData data={socketioGroup?.entities} />
			<JsonData data={socketioGroup?.pendingEntities} />
			<JsonData data={socketioGroup?.accessPolicies} />
			<JsonData data={socketioGroup?.accessRights} /> -->
			<JsonData data={socketioGroup?.hierarchies} />
		</div>
	{/if}

	{#snippet newGroupNameField()}
		<div class="input-filled input-base-content mb-2 {newMultipleGroups ? '' : ''}">
			<input
				id="new-group-name"
				type="text"
				placeholder="Name the demo resource"
				class="input input-sm md:input-md shadow-shadow flex-1 shadow-inner"
				name="group-name"
				bind:value={socketioGroup.pendingEntities[0].name}
			/>
			<label class="input-filled-label" for="new-group-name">Name</label>
		</div>
	{/snippet}

	{#snippet existingGroupsHeader()}
		<h5 class="title-small md:title lg:title-large text-base-content card-title">
			Add existing groups to {ueberGroup?.name || `this ${groupKind}`}
			<p class="title text-base-content card-title text-center">
				Click on a groups to add to this {groupKind.replace('-', '')}.
			</p>
			<div class="mb-2 flex flex-1 items-center gap-1">
				<label class="label label-text text-base-content" for="new-group-inherit"
					>Inherit rights from {ueberGroup?.name || `this ${groupKind}`}:
				</label>
				<input
					id="new-group-inherit"
					type="checkbox"
					class="switch-info switch"
					bind:checked={existingGroupInherit}
				/>
			</div>
		</h5>
	{/snippet}

	<div class="grid grid-cols-1 justify-around gap-4 pb-4 md:grid-cols-2">
		<Card id={socketioGroup?.pendingEntities[0]?.id ?? 'new-group-card'} extraClasses="max-h-120">
			{#snippet header()}
				<h5 class="title-small md:title lg:title-large text-base-content card-title">
					New group for {ueberGroup?.name || `this ${groupKind}`}
				</h5>
			{/snippet}
			{#if socketioGroup?.pendingEntities[0]}
				<div class="w-full overflow-x-auto">
					{#if newMultipleGroups}
						<div class="flex flex-row items-end">
							{@render newGroupNameField()}
							<span class="flex-1 pb-3">{newGroupSuffix}</span>
						</div>
					{:else}
						{@render newGroupNameField()}
					{/if}
					<div class="textarea-filled textarea-base-content w-full">
						<textarea
							id="new-group-description"
							class="textarea shadow-shadow shadow-inner"
							placeholder="Describe the demo resource here."
							name="groupdescription"
							bind:value={socketioGroup.pendingEntities[0].description}></textarea>
						<label class="textarea-filled-label" for="new-group-description"> Description </label>
					</div>
					<div class="input-filled input-base-content mb-2 w-full">
						<input
							id="new-group-label"
							type="text"
							class="input input-sm md:input-md shadow-shadow shadow-inner"
							placeholder="relationship label"
							bind:value={labelPending}
							aria-invalid={Boolean(labelPending) && !isKebabCase(labelPending)}
						/>
						<label class="input-filled-label" for="new-group-label">Label</label>
						{#if newLabelSuffix}
							<p class="label-text">Labels get the suffix {newLabelSuffix}.</p>
						{/if}
						<p class="label-text">
							Optional; unique among this parent's groups. Use lowercase letters, digits and
							hyphens.
						</p>
					</div>
					{#if creationError}
						<p class="text-error" role="alert">{creationError}</p>
					{/if}
					<!-- TBD: make snippet and put into footer -->
					<div
						class="label-text mb-2 flex flex-1 items-center gap-1 {newGroupInherit
							? 'text-base-content'
							: 'text-base-content/30'}"
					>
						<input
							id="existing_group-inherit"
							type="checkbox"
							class="switch-info switch"
							bind:checked={newGroupInherit}
						/>
						<label class="label" for="existing_group-inherit"
							>Inherit rights from {ueberGroup?.name || `this ${groupKind}`}
						</label>
					</div>
					<div class="flex h-11 flex-row">
						<div
							class="label-text mb-2 flex flex-1 items-center gap-1 {newMultipleGroups
								? 'text-base-content'
								: 'text-base-content/30'}"
						>
							<input
								id="multiple-new-groups"
								type="checkbox"
								class="switch-info switch"
								bind:checked={newMultipleGroups}
							/>
							<label class="label" for="multiple-new-groups"
								>Add multiple groups with suffix
							</label>
							<input
								id="multiple-groups-start"
								type="number"
								placeholder={multipleGroupsSuffixes.start.toString()}
								class="input shadow-shadow flex-2 shadow-inner"
								name="multiple-groups-suffix-start"
								disabled={!newMultipleGroups}
								bind:value={multipleGroupsSuffixes.start}
							/>
							<span class="label flex-1"> to</span>
							<input
								id="multiple-groups-end"
								type="number"
								placeholder={multipleGroupsSuffixes.end.toString()}
								class="input shadow-shadow flex-2 shadow-inner"
								name="multiple-groups-suffix-end"
								disabled={!newMultipleGroups}
								bind:value={multipleGroupsSuffixes.end}
							/>
							<span class="flex-grow"></span>
						</div>
						<button
							class="btn-success-container btn btn-circle btn-gradient shadow-outline shrink shadow-sm"
							aria-label="Send Icon Button"
							onclick={() => addNewGroup()}
							data-overlay="#add-ueber-group-modal"
						>
							<span class="icon-[tabler--send-2]"></span>
						</button>
					</div>
				</div>
			{:else}
				<div class="label text-error">
					<span class="icon-[svg-spinners--12-dots-scale-rotate] size-6"></span>connecting ...
				</div>
			{/if}
		</Card>
		{#if debug}
			<div class="flex flex-col gap-2">
				<p>pendingGroup</p>
				<JsonData data={socketioGroup?.pendingEntities[0]} />
			</div>
		{/if}
		<Card id="existing-groups" header={existingGroupsHeader}>
			{#if unlinkedGroups !== undefined && unlinkedGroups.length > 0}
				<dl class="divider-outline divide-y">
					{#each unlinkedGroups as group (group.id)}
						<!-- TBD: debug crossfade in connection with empty lists -->
						<div in:receiveGroupCrossfade={{ key: group }} out:sendGroupCrossfade={{ key: group }}>
							<IdentityListItem
								identity={group}
								link={() => socketioGroup.link(group.id, ueberGroup?.id, existingGroupInherit)}
							/>
						</div>
					{/each}
				</dl>
			{:else}
				<div
					class="alert alert-warning bg-warning-container/20 text-warning-container-content/80 label-large text-center"
					role="alert"
				>
					No Groups found for this user.
				</div>
			{/if}
		</Card>
		{#if debug}
			<JsonData data={unlinkedGroups} />
		{/if}
	</div>

	<Heading id="add-user">Add user</Heading>

	{#snippet existingUserHeader()}
		<h5 class="title-small md:title lg:title-large text-base-content card-title">
			Add existing users to {ueberGroup?.name || `this ${groupKind}`}
			<p class="title text-base-content card-title text-center">
				Click on a users to add to this {groupKind.replace('-', '')}.
			</p>
			<div class="mb-2 flex flex-1 items-center gap-1">
				<label class="label label-text text-base-content" for="new-group-inherit"
					>Inherit rights from {ueberGroup?.name || `this ${groupKind}`}:
				</label>
				<input
					id="new-group-inherit"
					type="checkbox"
					class="switch-info switch"
					bind:checked={existingGroupInherit}
				/>
			</div>
		</h5>
	{/snippet}

	<div class={debug ? 'grid grid-cols-2 justify-around gap-4 pb-4' : 'py-4'}>
		<Card id="users" header={existingUserHeader}>
			{#if allOtherMicrosoftUsers?.length > 0}
				<dl class="divider-outline divide-y">
					{#each allOtherMicrosoftUsers as user (user.id)}
						<div class="px-4 py-6 text-base sm:flex sm:flex-row sm:gap-4 sm:px-0">
							<dt class="text-base-content title-small flex-1">{user.displayName}</dt>
							<dd class="text-base-content/80 mt-1 flex-2">{user.mail}</dd>
							<!-- TBD: debug crossfade in connection with empty lists -->
							<!-- <div in:receiveUserCrossfade={{ key: user }} out:sendUserCrossfade={{ key: user }}>
						<IdentityListItem identity={user} link={linkUser} /> -->
						</div>
					{/each}
				</dl>
			{:else}
				<div
					class="alert alert-warning bg-warning-container/20 text-warning-container-content/80 label-large text-center"
					role="alert"
				>
					No Users found.
				</div>
			{/if}
		</Card>
		{#if debug}
			<JsonData data={allOtherMicrosoftUsers} />
		{/if}
	</div>
{:else}
	<Heading id="error">Error</Heading>
	<p>No {groupKind === 'Ueber-Group' ? 'Ueber Group' : 'Group'} found.</p>
{/if}

<ul class="title bg-warning-container/80 text-warning-container-content mt-4 rounded-2xl">
	<li class="p-2">
		Develop Account linking module. Return a SvelteMap with [userId, foreignAccount]
	</li>
	<li class="p-2">
		map foreign accounts into strucutre of fssb23 identities for displaying possibilities, for
		eksample in ShareItems, lists, and so on.
	</li>
	<li class="p-2">Add user to ueber-group.</li>
	<li class="p-2">Turn into components to reuse with groups and subgroups.</li>
</ul>

<ul class="title bg-warning-container/60 text-warning-container-content mt-4 rounded-2xl">
	<li class="p-2">
		For resource hierarchies (protected resources) also add the order functionality by drag and
		drop.
	</li>
</ul>

{#if debug}
	<JsonData data={page} />
{/if}
