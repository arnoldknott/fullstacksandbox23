import { flushSync } from 'svelte';
import { v4 } from 'uuid';
import { afterEach, beforeEach, describe, expect, test } from 'vitest';

import { Action, IdentityType, PUBLIC_IDENTITY_ID } from './accessHandler';
import { EntityContainer } from './entityContainer.svelte';

type AnyEntityExtended = {
	id: string;
	name: string;
	creation_date?: Date;
	last_modified_date?: Date;
	// other properties...
};

describe('EntityContainer', () => {
	let entityContainer: EntityContainer<AnyEntityExtended>;

	let cleanup: () => void;
	beforeEach(() => {
		cleanup = $effect.root(() => {
			$effect(() => {
				entityContainer = new EntityContainer<AnyEntityExtended>();
			});
		});
	});
	afterEach(() => {
		cleanup();
	});

	test('should initialize with empty states', () => {
		expect(entityContainer.entities).toEqual([]);
		expect(entityContainer.pendingEntities).toEqual([]);
		expect(entityContainer.identities).toEqual([]);
		expect(entityContainer.accessPolicies).toEqual({});
		expect(entityContainer.accessRights).toEqual({});
		expect(entityContainer.hierarchies).toEqual({});
		expect(entityContainer.selections).toEqual({});
	});

	test('should getters and setters for all properties', () => {
		// Entities:
		const entity = { id: v4(), name: 'Test Entity' };
		entityContainer.entities = [entity];
		expect(entityContainer.entities).toEqual([entity]);
		entityContainer.entities = [];
		expect(entityContainer.entities).toEqual([]);
		// Pending Entities:
		const pendingEntity = { id: v4(), name: 'Pending Entity' };
		entityContainer.pendingEntities = [pendingEntity];
		expect(entityContainer.pendingEntities).toEqual([pendingEntity]);
		entityContainer.pendingEntities = [];
		expect(entityContainer.pendingEntities).toEqual([]);
		// Identities:
		const identity = { id: v4(), name: 'Test Identity', type: IdentityType.USER };
		entityContainer.identities = [identity];
		expect(entityContainer.identities).toEqual([identity]);
		entityContainer.identities = [];
		expect(entityContainer.identities).toEqual([]);
		// Access Policies:
		const accessPolicy = {
			resource_id: v4(),
			identity_id: v4(),
			action: Action.READ,
			public: false
		};
		const accessPolicyKey = v4();
		entityContainer.accessPolicies = { [accessPolicyKey]: [accessPolicy] };
		expect(entityContainer.accessPolicies).toEqual({ [accessPolicyKey]: [accessPolicy] });
		entityContainer.accessPolicies = {};
		expect(entityContainer.accessPolicies).toEqual({});
		const publicAccessPolicy = {
			resource_id: v4(),
			action: Action.READ,
			public: true
		};
		const publicAccessPolicyKey = v4();
		entityContainer.accessPolicies = { [publicAccessPolicyKey]: [publicAccessPolicy] };
		expect(entityContainer.accessPolicies).toEqual({
			[publicAccessPolicyKey]: [publicAccessPolicy]
		});
		entityContainer.accessPolicies = {};
		expect(entityContainer.accessPolicies).toEqual({});
		// Access Rights:
		const accessRight = { [v4()]: Action.READ };
		entityContainer.accessRights = accessRight;
		expect(entityContainer.accessRights).toEqual(accessRight);
		entityContainer.accessRights = {};
		expect(entityContainer.accessRights).toEqual({});
		const hierarchy = { child_id: v4(), parent_id: v4() };
		entityContainer.hierarchies = { '1': [hierarchy] };
		expect(entityContainer.hierarchies).toEqual({ '1': [hierarchy] });
		entityContainer.hierarchies = {};
		expect(entityContainer.hierarchies).toEqual({});
		const otherHierarchy = { child_id: v4(), parent_id: v4(), inherit: true, order: 1 };
		entityContainer.hierarchies = { '1': [otherHierarchy] };
		expect(entityContainer.hierarchies).toEqual({ '1': [otherHierarchy] });
		entityContainer.hierarchies = {};
		expect(entityContainer.hierarchies).toEqual({});
		// Selections:
		const selection = [v4()];
		entityContainer.selections = { testSelection: selection };
		expect(entityContainer.selections).toEqual({ testSelection: selection });
		entityContainer.selections = {};
		expect(entityContainer.selections).toEqual({});
	});

	test('should manage pending entities', () => {
		const pendingEntity = { name: 'Pending Entity' };
		entityContainer.createPending(pendingEntity);
		expect(entityContainer.pendingEntities.map((e) => e.name)).toContain(pendingEntity.name);
		const begining_of_id = entityContainer.pendingEntities[0].id.split('_')[0];
		expect(begining_of_id).toBe('new');
		entityContainer.pendingEntities = [];
		expect(entityContainer.pendingEntities).toEqual([]);
	});

	test('should manage pending access policies', () => {
		const entityId = 'new_' + Math.random().toString(36).substring(2, 9);
		const policy = { resource_id: entityId, identity_id: v4(), action: Action.READ };
		entityContainer.addPendingAccessPolicy(entityId, policy);
		expect(entityContainer.accessPolicies[entityId]).toContainEqual(policy);
		const public_policy = {
			resource_id: entityId,
			identity_id: PUBLIC_IDENTITY_ID,
			action: Action.READ,
			public: true
		};
		entityContainer.addPendingAccessPolicy(entityId, public_policy);
		expect(entityContainer.accessPolicies[entityId]).toContainEqual(public_policy);
		const existingEntityId = v4();
		const policyForExistingEntity = {
			resource_id: existingEntityId,
			identity_id: v4(),
			action: Action.WRITE
		};
		entityContainer.addPendingAccessPolicy(existingEntityId, policyForExistingEntity);
		expect(entityContainer.accessPolicies[existingEntityId]).toBeUndefined();
	});

	test('should add entity_id as default resource_id for pending access policies', () => {
		const entityId = 'new_' + Math.random().toString(36).substring(2, 9);
		const policy = { identity_id: v4(), action: Action.READ };
		entityContainer.addPendingAccessPolicy(entityId, policy);
		expect(entityContainer.accessPolicies[entityId]).toContainEqual({
			resource_id: entityId,
			...policy
		});
	});

	test('should manage pending hierarchies', () => {
		const entityId = 'new_' + Math.random().toString(36).substring(2, 9);
		const hierarchy = { child_id: v4(), parent_id: v4() };
		entityContainer.addPendingHierarchy(entityId, hierarchy);
		expect(entityContainer.hierarchies[entityId]).toContainEqual(hierarchy);
		const existingChildId = v4();
		const hierarchyForExistingEntity = { child_id: existingChildId, parent_id: v4() };
		entityContainer.addPendingHierarchy(existingChildId, hierarchyForExistingEntity);
		expect(entityContainer.hierarchies[existingChildId]).toBeUndefined();
	});

	test('should remove pending hierarchies on either end of the pending entity', () => {
		const entityId = 'new_' + Math.random().toString(36).substring(2, 9);
		const parentId = v4();
		const childId = v4();
		entityContainer.addPendingHierarchy(entityId, { parent_id: parentId });
		entityContainer.addPendingHierarchy(entityId, { parent_id: entityId, child_id: childId });
		entityContainer.removePendingHierarchy(entityId, parentId, entityId);
		expect(entityContainer.hierarchies[entityId]).toEqual([
			{ parent_id: entityId, child_id: childId }
		]);
	});

	test('should add entity_id as default child_id for pending hierarchies', () => {
		const entityId = 'new_' + Math.random().toString(36).substring(2, 9);
		const hierarchy = { parent_id: v4() };
		entityContainer.addPendingHierarchy(entityId, hierarchy);
		expect(entityContainer.hierarchies[entityId]).toContainEqual({
			child_id: entityId,
			...hierarchy
		});
	});

	test('should manage selections', () => {
		const entity1 = { id: v4(), name: 'Entity 1' };
		const entity2 = { id: v4(), name: 'Entity 2' };
		entityContainer.entities = [entity1, entity2];
		entityContainer.addSelection('testSelection', [entity1.id]);
		expect(entityContainer.getSelectedEntities('testSelection')).toEqual([entity1]);
		entityContainer.addToSelection('testSelection', [entity2.id]);
		expect(entityContainer.getSelectedEntities('testSelection')).toEqual([entity1, entity2]);
		entityContainer.removeFromSelection('testSelection', [entity1.id]);
		expect(entityContainer.getSelectedEntities('testSelection')).toEqual([entity2]);
		entityContainer.removeSelection('testSelection');
		expect(entityContainer.selections).toEqual({});
	});

	test('should create filtered entity selection', () => {
		const entity1 = { id: v4(), name: 'Entity 1' };
		const entity2 = { id: v4(), name: 'Entity 2' };
		const entity3 = { id: v4(), name: 'Something else 3' };
		const entity4 = { id: v4(), name: 'Entity 4' };
		entityContainer.entities = [entity1, entity2, entity3, entity4];
		const cleanup = $effect.root(() => {
			entityContainer.createFilteredEntitySelection(
				'filteredSelection',
				(e) => e.name.slice(0, 6) === 'Entity'
			);
			entityContainer.createFilteredEntitySelection(
				'invertedFilteredSelection',
				(e) => e.name.slice(0, 6) !== 'Entity'
			);
		});
		flushSync();
		expect(entityContainer.getSelectedEntities('filteredSelection')).toEqual([
			entity1,
			entity2,
			entity4
		]);
		expect(entityContainer.getSelectedEntities('invertedFilteredSelection')).toEqual([entity3]);
		cleanup();
	});

	// test('should create all linked selection', () => {
	// 	const entity1 = { id: v4(), name: 'Entity 1' };
	// 	const entity2 = { id: v4(), name: 'Entity 2' };
	// 	const entity3 = { id: v4(), name: 'Entity 3' };
	// 	const entity4 = { id: v4(), name: 'Entity 4' };
	// 	entityContainer.entities = [entity1, entity2, entity3, entity4];
	// 	const parentId1 = v4();
	// 	const parentId2 = v4();
	// 	const hierarchy12 = { child_id: entity1.id, parent_id: parentId1 };
	// 	const hierarchy13 = { child_id: entity2.id, parent_id: parentId1, inherit: true };
	// 	const hierarchy24 = { child_id: entity4.id, parent_id: parentId2 };
	// 	entityContainer.parents = {
	// 		[entity1.id]: [hierarchy12, hierarchy13],
	// 		[entity2.id]: [hierarchy24],
	// 		[entity3.id]: [hierarchy13],
	// 		[entity4.id]: [hierarchy24]
	// 	};
	// 	const cleanup = $effect.root(() => {
	// 		entityContainer.createLinkedSelection('linkedToEntity1', false, entity1.id);
	// 		entityContainer.createLinkedSelection('linkedToEntity2', false, entity2.id);
	// 		entityContainer.createLinkedSelection('linkedToEntity1Inverted', true, entity1.id);
	// 	});
	// 	flushSync(() => {});
	// 	expect(entityContainer.getSelectedEntities('linkedToEntity1')).toEqual([entity2, entity3]);
	// 	expect(entityContainer.getSelectedEntities('linkedToEntity2')).toEqual([entity1, entity4]);
	// 	expect(entityContainer.getSelectedEntities('linkedToEntity1Inverted')).toEqual([entity4]);
	// 	cleanup();
	// });

	test('should create user has specific access right selection', () => {
		const entity1 = { id: v4(), name: 'Entity 1' };
		const entity2 = { id: v4(), name: 'Entity 2' };
		const entity3 = { id: v4(), name: 'Entity 3' };
		const entity4 = { id: v4(), name: 'Entity 4' };
		entityContainer.entities = [entity1, entity2, entity3, entity4];
		const accessRight1 = { [entity1.id]: Action.OWN };
		const accessRight2 = { [entity2.id]: Action.WRITE };
		const accessRight3 = { [entity3.id]: Action.CONNECT };
		const accessRight4 = { [entity4.id]: Action.READ };
		entityContainer.accessRights = {
			...accessRight1,
			...accessRight2,
			...accessRight3,
			...accessRight4
		};
		const cleanup = $effect.root(() => {
			entityContainer.createUserHasSpecificAccessRightSelection('ownSelection', Action.OWN);
			entityContainer.createUserHasSpecificAccessRightSelection('writeSelection', Action.WRITE);
			entityContainer.createUserHasSpecificAccessRightSelection('connectSelection', Action.CONNECT);
			entityContainer.createUserHasSpecificAccessRightSelection('readSelection', Action.READ);
		});
		flushSync();
		expect(entityContainer.getSelectedEntities('ownSelection')).toEqual([entity1]);
		expect(entityContainer.getSelectedEntities('writeSelection')).toEqual([entity2]);
		expect(entityContainer.getSelectedEntities('connectSelection')).toEqual([entity3]);
		expect(entityContainer.getSelectedEntities('readSelection')).toEqual([entity4]);
		cleanup();
	});

	// test('should create access policy resource selection', () => {
	// 	const entity1 = { id: v4(), name: 'Entity 1' };
	// 	const entity2 = { id: v4(), name: 'Entity 2' };
	// 	const entity3 = { id: v4(), name: 'Entity 3' };
	// 	const entity4 = { id: v4(), name: 'Entity 4' };
	// 	entityContainer.entities = [entity1, entity2, entity3, entity4];
	// 	const accessPolicy1 = { resource_id: entity1.id, action: Action.READ, public: false };
	// 	const accessPolicy2 = { resource_id: entity2.id, action: Action.WRITE, public: false };
	// 	const accessPolicy3 = { resource_id: entity3.id, action: Action.CONNECT, public: false };
	// 	const accessPolicy4 = { resource_id: entity4.id, action: Action.READ, public: false };
	// 	const accessPolicyKey1 = v4();
	// 	const accessPolicyKey2 = v4();
	// 	const accessPolicyKey3 = v4();
	// 	const accessPolicyKey4 = v4();
	// 	entityContainer.accessPolicies = {
	// 		[accessPolicyKey1]: [accessPolicy1],
	// 		[accessPolicyKey2]: [accessPolicy2],
	// 		[accessPolicyKey3]: [accessPolicy3],
	// 		[accessPolicyKey4]: [accessPolicy4]
	// 	};
	// 	const cleanup = $effect.root(() => {
	// 		entityContainer.createAccessPolicyResourceSelection(
	// 			'readResources',
	// 			(policy) => policy.action === Action.READ
	// 		);
	// 		entityContainer.createAccessPolicyResourceSelection(
	// 			'writeResources',
	// 			(policy) => policy.action === Action.WRITE
	// 		);
	// 	});
	//     flushSync();
	// 	expect(entityContainer.getSelectedEntities('readResources')).toEqual([entity1, entity4]);
	// 	expect(entityContainer.getSelectedEntities('writeResources')).toEqual([entity2]);
	// cleanup();
	// });

	// test('should create access policy identity selection', () => {
	// 	const entity1 = { id: v4(), name: 'Entity 1' };
	// 	const entity2 = { id: v4(), name: 'Entity 2' };
	// 	const entity3 = { id: v4(), name: 'Entity 3' };
	// 	const entity4 = { id: v4(), name: 'Entity 4' };
	// 	entityContainer.entities = [entity1, entity2, entity3, entity4];
	// 	const identity1 = { id: v4(), name: 'Identity 1' };
	// 	const identity2 = { id: v4(), name: 'Identity 2' };
	// 	const identity3 = { id: v4(), name: 'Identity 3' };
	// 	const identity4 = { id: v4(), name: 'Identity 4' };
	// 	entityContainer.identities = [identity1, identity2, identity3, identity4];
	// 	const accessPolicy1 = {
	// 		resource_id: entity1.id,
	// 		identity_id: identity1.id,
	// 		action: Action.READ,
	// 		public: false
	// 	};
	// 	const accessPolicy2 = {
	// 		resource_id: entity2.id,
	// 		identity_id: identity2.id,
	// 		action: Action.WRITE,
	// 		public: false
	// 	};
	// 	const accessPolicy3 = {
	// 		resource_id: entity3.id,
	// 		identity_id: identity3.id,
	// 		action: Action.CONNECT,
	// 		public: false
	// 	};
	// 	const accessPolicy4 = {
	// 		resource_id: entity4.id,
	// 		identity_id: identity4.id,
	// 		action: Action.READ,
	// 		public: false
	// 	};
	// 	const accessPolicyKey1 = v4();
	// 	const accessPolicyKey2 = v4();
	// 	const accessPolicyKey3 = v4();
	// 	const accessPolicyKey4 = v4();
	// 	entityContainer.accessPolicies = {
	// 		[accessPolicyKey1]: [accessPolicy1],
	// 		[accessPolicyKey2]: [accessPolicy2],
	// 		[accessPolicyKey3]: [accessPolicy3],
	// 		[accessPolicyKey4]: [accessPolicy4]
	// 	};
	// 	const cleanup = $effect.root(() => {
	// 		entityContainer.createAccessPolicyIdentitySelection(
	// 			'identity1Resources',
	// 			(policy) => policy.identity_id === identity1.id
	// 		);
	// 		entityContainer.createAccessPolicyIdentitySelection(
	// 			'identity2Resources',
	// 			(policy) => policy.identity_id === identity2.id
	// 		);
	// 		entityContainer.createAccessPolicyIdentitySelection(
	// 			'identity3Resources',
	// 			(policy) => policy.identity_id === identity3.id
	// 		);
	// 		entityContainer.createAccessPolicyIdentitySelection(
	// 			'identity4Resources',
	// 			(policy) => policy.identity_id === identity4.id
	// 		);
	// 	});
	//     flushSync();
	// 	expect(entityContainer.getSelectedEntities('identity1Resources')).toEqual([entity1]);
	// 	expect(entityContainer.getSelectedEntities('identity2Resources')).toEqual([entity2]);
	// 	expect(entityContainer.getSelectedEntities('identity3Resources')).toEqual([entity3]);
	// 	expect(entityContainer.getSelectedEntities('identity4Resources')).toEqual([entity4]);
	// cleanup();
	// });

	test('should create sorted selection', () => {
		const entity1 = { id: v4(), name: 'Entity 1', creation_date: '2024-01-01' };
		const entity2 = { id: v4(), name: 'Entity 2', creation_date: '2024-03-01' };
		const entity3 = { id: v4(), name: 'Entity 3', creation_date: '2024-02-01' };
		const entity4 = { id: v4(), name: 'Entity 4' };
		entityContainer.entities = [entity1, entity2, entity3, entity4];
		const cleanup = $effect.root(() => {
			entityContainer.createSortedSelection('sortedByCreationDate', 'creation_date');
			entityContainer.createSortedSelection('sortedByCreationDateDesc', 'creation_date', false);
		});
		flushSync();
		expect(entityContainer.getSelectedEntities('sortedByCreationDate')).toEqual([
			entity1,
			entity3,
			entity2,
			entity4
		]);
		expect(entityContainer.getSelectedEntities('sortedByCreationDateDesc')).toEqual([
			entity2,
			entity3,
			entity1,
			entity4
		]);
		cleanup();
	});

	test('keeps new and updated entries at the bottom when sorting by last modified date ascending', () => {
		const older = { id: v4(), name: 'Older', last_modified_date: new Date('2026-12-01T10:00:00Z') };
		const newer = { id: v4(), name: 'Newer', last_modified_date: new Date('2026-12-01T11:00:00Z') };
		const latest = {
			id: v4(),
			name: 'Latest',
			last_modified_date: new Date('2026-12-01T12:00:00Z')
		};
		entityContainer.entities = [newer, older];
		const cleanup = $effect.root(() => {
			entityContainer.createSortedSelection('lastModified', 'last_modified_date', true);
		});
		flushSync();
		expect(entityContainer.getSelectedEntities('lastModified')).toEqual([older, newer]);

		// Live transfers insert new entries at the beginning of the source collection.
		entityContainer.entities.unshift(latest);
		flushSync();
		expect(entityContainer.getSelectedEntities('lastModified')).toEqual([older, newer, latest]);

		entityContainer.entities.find((entity) => entity.id === older.id)!.last_modified_date =
			new Date('2026-12-01T13:00:00Z');
		flushSync();
		expect(entityContainer.getSelectedEntities('lastModified').map((entity) => entity.id)).toEqual([
			newer.id,
			latest.id,
			older.id
		]);
		cleanup();
	});

	test('should throw error when creating all linked selection without parentId', () => {
		const cleanup = $effect.root(() => {
			expect(() =>
				entityContainer.createLinkedSelection('test', false, undefined as unknown as string)
			).toThrowError(
				"Parent ID must be provided either as an argument or as the EntityContainer's parentId property."
			);
		});
		cleanup();
	});
});
