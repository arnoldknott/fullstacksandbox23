import { io, type ManagerOptions, type Socket, type SocketOptions } from 'socket.io-client';
import { getContext } from 'svelte';

import { Action, PUBLIC_IDENTITY_ID } from './accessHandler';
import { namespaceReadOnlyFields } from './entities';
import {
	EntityContainer,
	type EntityContainerConfiguration,
	type EntityContainerInterface
} from './entityContainer.svelte';
import { getSessionLifecycleContext, type SessionLifecycle } from './session';
import type { AccessPolicy, AnyEntityExtended, BackendAPIConfiguration, Hierarchy } from './types';

/**
 * Match backend configuration of what is read on connect
 */
type QueryParameters = {
	'request-access-data'?: boolean;
	'identity-ids'?: string;
	'resource-ids'?: string;
	'parent-id'?: string;
	'data-on-connect'?: 'false';
	'join-admin-room'?: boolean;
};

/**
 * Adhere to Partial<ManagerOptions & SocketOptions> from socket.io-client.
 */
export type SocketioConnection = {
	namespace?: string;
	sessionId?: string;
	parentId?: string;
	queryParams?: Omit<QueryParameters, 'parent-id' | 'data-on-connect'>;
	overrides?: Partial<ManagerOptions & SocketOptions>;
};

export type SocketioStatus =
	| { success: 'created'; id: string; submitted_id: string }
	| { success: 'updated'; id: string }
	| { success: 'deleted'; id: string }
	| { success: 'shared'; id: string; ancestor_id?: string }
	| { success: 'unshared'; id: string; ancestor_id?: string }
	| {
			success: 'linked';
			id: string;
			parent_id: string;
			inherit: boolean;
			label: string | null;
			order?: number;
			ancestor_id?: string;
	  }
	| {
			success: 'link-updated';
			id: string;
			parent_id: string;
			child_id?: string;
			inherit?: boolean;
			label: string | null;
			order?: number;
			ancestor_id?: string;
	  }
	| { success: 'moved'; id: string }
	| { success: 'unlinked'; id: string; parent_id: string; ancestor_id?: string }
	| {
			error: 'access';
			code: 'authentication-expired' | 'authorization-failed';
			submitted_id?: string;
	  }
	| { error: 'connection'; code: 'connection-failed' }
	| { error: 'other'; detail: string; submitted_id?: string };

/**
 * Either disable via boolean or override via callback
 */
type SocketioHandlers<T> = {
	transferred?: boolean | ((data: T) => void);
	deleted?: boolean | ((resourceId: string) => void);
	status?: boolean | ((status: SocketioStatus) => void);
};

export type EntitySnapshot<T extends AnyEntityExtended = AnyEntityExtended> = {
	entities: T[];
	cursor: number;
};

type SubscriptionResult = { subscribed: string[]; rejected: string[] } | { error: string };

type SocketioConnectError = Error & {
	data?: { code?: string };
};

export type SocketioConfiguration<T extends AnyEntityExtended = AnyEntityExtended> = Partial<
	Omit<EntityContainerConfiguration<T>, 'parentId'> & SocketioHandlers<T>
> & {
	snapshot?: EntitySnapshot<T>;
	submitOnly?: boolean;
};

export class SocketIO<T extends AnyEntityExtended = AnyEntityExtended>
	extends EntityContainer<T>
	implements EntityContainerInterface<T>
{
	private static readonly subscriptionBatchLimit = 500;
	public client: Socket;
	private readonly sessionLifecycle: SessionLifecycle;
	readonly #namespace: string | undefined;
	private readonly subscriptionStatusHandler: SocketioHandlers<T>['status'];

	constructor(connection: SocketioConnection, configuration: SocketioConfiguration<T> = {}) {
		super({ parentId: connection.parentId, ...configuration });
		this.#namespace = connection.namespace;
		this.subscriptionStatusHandler = configuration.status;
		this.sessionLifecycle = getSessionLifecycleContext();
		if (configuration.snapshot) this.seedSnapshot(configuration.snapshot);
		configuration = {
			...configuration,
			...(configuration.submitOnly ? { transferred: false, deleted: false } : {})
		};
		const backendAPIConfiguration: BackendAPIConfiguration = getContext('backendAPIConfiguration');
		const backendFqdn = backendAPIConfiguration.backendFqdn;
		const socketioServerUrl = backendFqdn.startsWith('localhost')
			? `http://${backendFqdn}`
			: `https://${backendFqdn}`;
		// TBD: match the backend scheme to the page scheme, so a LAN-IP dev host (plain http)
		// and a deployed https host both work without assuming https for every non-localhost host.
		// Requires BACKEND_FQDN to point at a LAN-reachable host (not localhost) when testing from other devices.
		// const scheme =
		// 	typeof window !== 'undefined' && window.location.protocol === 'http:' ? 'http' : 'https';
		// const socketioServerUrl = `${scheme}://${backendFqdn}`;

		const queryParams: QueryParameters = { ...(connection.queryParams ?? {}) };
		if (queryParams['identity-ids']) {
			// the public sentinel id is client-side only and has no backend room to join
			queryParams['identity-ids'] = queryParams['identity-ids']
				.split(',')
				.filter((identityId) => identityId !== PUBLIC_IDENTITY_ID)
				.join(',');
		}
		if (connection.parentId && !configuration.submitOnly) {
			queryParams['parent-id'] = connection.parentId;
		}

		if (configuration.snapshot || configuration.submitOnly)
			queryParams['data-on-connect'] = 'false';

		this.client = io(socketioServerUrl + connection.namespace, {
			path: backendAPIConfiguration.socketIOPath,
			auth: async (callback) => {
				if (!connection.sessionId) {
					callback({});
					return;
				}
				try {
					const response = await fetch('/api/v1/socketio-ticket', { method: 'POST' });
					if (response.status === 401) {
						this.sessionLifecycle.reauthenticate(this.client);
						return;
					}
					if (!response.ok) {
						callback({});
						return;
					}
					const { ticket } = (await response.json()) as { ticket: string };
					callback({ 'admission-ticket': ticket });
				} catch {
					callback({});
				}
			},
			query: queryParams,
			forceNew: true,
			...connection.overrides
		});
		this.client.on('connect_error', (error: SocketioConnectError) => {
			if (
				error.data?.code === 'authentication-expired' ||
				error.data?.code === 'reauthentication-required'
			) {
				this.sessionLifecycle.reauthenticate(this.client);
			}
		});
		this.client.on('connect', () => {
			void this.sessionLifecycle.touchIfDue(this.client);
			if (configuration.snapshot && !configuration.submitOnly) {
				void this.subscribeToSnapshot({
					entities: this.entities,
					cursor: configuration.snapshot.cursor
				});
			}
		});

		if (this.pendingTemplate) this.createPending();
		// simulate delay for testing UI elements like forms to create a new entity, that depend on the pendingEntity
		// if (this.pendingTemplate) {
		// 	setTimeout(() => {
		// 		this.createPending();
		// 	}, 3000);
		// }

		// if handlers are not disabled, add the provided handler or the default one:
		if (configuration.transferred !== false) {
			this.client.on('transferred', (data: T) => {
				if (typeof configuration.transferred === 'function') {
					configuration.transferred(data);
				} else {
					this.handleTransferred(data);
				}
			});
		}
		if (configuration.deleted !== false) {
			this.client.on('deleted', (id: string) => {
				if (typeof configuration.deleted === 'function') {
					configuration.deleted(id);
				} else {
					this.handleDeleted(id);
				}
			});
		}
		this.client.on('status', (status: SocketioStatus) => {
			this.handleProtocolStatus(status);
			if ('success' in status) void this.sessionLifecycle.touchIfDue(this.client);
			if (configuration.status === false) return;
			if (typeof configuration.status === 'function') {
				configuration.status(status);
			} else {
				this.handleStatus(status);
			}
		});
	}

	get namespace(): string | undefined {
		return this.#namespace;
	}

	private handleProtocolStatus(status: SocketioStatus): void {
		if (
			'error' in status &&
			status.error === 'access' &&
			status.code === 'authentication-expired'
		) {
			this.sessionLifecycle.reauthenticate(this.client);
		}
	}

	private seedSnapshot(snapshot: EntitySnapshot<T>): void {
		this.entities = snapshot.entities;
		for (const entity of snapshot.entities) {
			this.accessPolicies[entity.id] = entity.access_policies ?? [];
			this.accessRights[entity.id] = entity.access_right ?? Action.READ;
			this.hierarchies[entity.id] = entity.hierarchies ?? [];
		}
	}

	private async subscribeToSnapshot(snapshot: EntitySnapshot<T>): Promise<void> {
		await this.subscribeEntityIds(
			snapshot.entities.map((entity) => entity.id),
			snapshot.cursor,
			true
		);
	}

	private async subscribeEntityIds(
		entityIds: string[],
		cursor?: number,
		reportRejected = true
	): Promise<void> {
		const batches = entityIds.length
			? Array.from(
					{ length: Math.ceil(entityIds.length / SocketIO.subscriptionBatchLimit) },
					(_, index) =>
						entityIds.slice(
							index * SocketIO.subscriptionBatchLimit,
							(index + 1) * SocketIO.subscriptionBatchLimit
						)
				)
			: [[]];

		for (const [index, entity_ids] of batches.entries()) {
			try {
				const result = (await this.client.timeout(10_000).emitWithAck('subscribe', {
					entity_ids,
					...(index === batches.length - 1 && cursor !== undefined ? { cursor } : {})
				})) as SubscriptionResult;
				if ('error' in result) {
					this.reportSubscriptionError(result.error);
					return;
				}
				if (result.rejected.length > 0) {
					this.removeRejectedEntities(result.rejected);
					if (reportRejected) {
						this.reportSubscriptionError(
							`Subscription rejected for entity ids: ${result.rejected.join(', ')}`
						);
					}
				}
			} catch {
				if (this.client.connected) {
					this.reportSubscriptionError('Subscription acknowledgement timed out.');
				}
				return;
			}
		}
		void this.sessionLifecycle.touchIfDue(this.client);
	}

	private revalidateSubscriptions(): void {
		const entityIds = this.entities.map((entity) => entity.id);
		if (entityIds.length) {
			void this.subscribeEntityIds(entityIds, undefined, false);
		}
	}

	private removeRejectedEntities(entityIds: string[]): void {
		for (const entityId of entityIds) this.handleDeleted(entityId);
	}

	private isInCurrentAncestorScope(status: { parent_id: string; ancestor_id?: string }): boolean {
		return Boolean(
			this.parentId && (status.parent_id === this.parentId || status.ancestor_id === this.parentId)
		);
	}

	/** Adds or updates the relationship from a link status in the hierarchies of `id`; returns whether it existed. */
	private upsertLinkedEdge(
		id: string,
		status: Extract<SocketioStatus, { success: 'linked' | 'link-updated' }>
	): boolean {
		const isEdge = (hierarchy: Hierarchy) =>
			hierarchy.parent_id === status.parent_id && hierarchy.child_id === status.id;
		const hierarchies = this.hierarchies[id] ?? [];
		const existing = hierarchies.find(isEdge);
		const edge: Hierarchy = {
			...existing,
			parent_id: status.parent_id,
			child_id: status.id,
			label: status.label
		};
		if (status.inherit !== undefined) edge.inherit = status.inherit;
		if (status.order !== undefined) edge.order = status.order;
		this.hierarchies[id] = existing
			? hierarchies.map((hierarchy) => (isEdge(hierarchy) ? edge : hierarchy))
			: [...hierarchies, edge];
		return Boolean(existing);
	}

	/** Unscoped connections hold entities on both ends of a relationship and patch each held end. */
	private applyUnscopedLinkStatus(
		status: Extract<SocketioStatus, { success: 'linked' | 'link-updated' | 'unlinked' }>
	): void {
		for (const id of [status.id, status.parent_id].filter(
			(id, index, ids) => ids.indexOf(id) === index
		)) {
			if (!this.entities.some((entity) => entity.id === id)) continue;
			if (status.success === 'unlinked') {
				this.hierarchies[id] = (this.hierarchies[id] ?? []).filter(
					(hierarchy) =>
						hierarchy.parent_id !== status.parent_id || hierarchy.child_id !== status.id
				);
			} else {
				this.upsertLinkedEdge(id, status);
			}
		}
	}

	private reportSubscriptionError(error: string): void {
		if (typeof this.subscriptionStatusHandler === 'function') {
			this.subscriptionStatusHandler({ error: 'other', detail: error });
		} else if (this.subscriptionStatusHandler !== false) {
			console.error('🧦🔥 SocketIO subscription error:', error);
		}
	}

	/**
	 * Submits an entity. The backend decides whether it is a create or an update
	 * based on whether `entity.id` is a UUID or a preliminary `new_*` id.
	 *
	 * When called without `entity`, the first entry in {@link pendingEntities} is submitted and
	 * a fresh pending entity is created automatically afterwards
	 */
	submitEntity(
		entity?: T,
		parent_id?: string,
		inherit?: boolean,
		label?: string
		// TBD: consider whether to assign a default from the pendingSubmitOptions here
		// or in constructor or below in the emit('submit')?
		// inherit: boolean = this.pendingSubmitOptions?.inherit || false
		// Also for 'parent_id', publicAccess and publicAction -
		// or use the pending AccessPolicies and pendingHierarchies for that?
		// publicAccess?: boolean,
		// publicAction?: Action
	): void {
		const autoSubmit = entity === undefined;
		const target = autoSubmit ? this.pendingEntities[0] : entity;
		if (!target) return;
		if (label !== undefined && !parent_id) {
			throw new Error('A relationship label requires a parent.');
		}
		const newId = target.id.startsWith('new_') ? target.id : undefined;
		// Create in flight: send this submit as an update once the real id arrived.
		if (newId && !this.markSubmitted(target)) {
			// Deleted meanwhile, the entity keeps its `new_*` id and is not sent again.
			this.afterCreated(newId, () => {
				if (!target.id.startsWith('new_')) this.submitEntity(target);
			});
			return;
		}
		const access_policies = newId ? this.accessPolicies[target.id] : [];
		const hierarchies = newId ? this.hierarchies[target.id] : [];
		const excludedFields = [
			'access_right',
			'access_policies',
			'hierarchies',
			'creation_date',
			'last_modified_date',
			...(this.namespace ? (namespaceReadOnlyFields[this.namespace] ?? []) : [])
		];
		const payload = Object.fromEntries(
			Object.entries(target).filter(([field]) => !excludedFields.includes(field))
		);
		this.client.emit('submit', {
			payload,
			...(parent_id ? { parent_id } : {}),
			...(inherit ? { inherit } : {}),
			...(label !== undefined ? { label } : {}),
			// ...(inherit ? { inherit } : { inherit: this.pendingSubmitOptions?.inherit || false }),
			...(access_policies ? { access_policies: access_policies } : {}),
			...(hierarchies ? { hierarchies: hierarchies } : {})
			// ...(publicAccess ? { public: publicAccess } : {}),
			// ...(publicAction ? { public_action: publicAction } : {})
		});
		// If auto-submitting, immediately create a fresh pending entity
		// to replace the one just submitted,
		// so form bindings remain valid.
		if (autoSubmit) this.createPending();
	}

	/**
	 * Submits all current {@link pendingEntities} in order. Shared options apply to every
	 * submission. The pending list is not automatically refilled afterwards.
	 */
	submitBulk(
		parent_id?: string,
		inherit?: boolean
		// publicAccess?: boolean,
		// publicAction?: Action
	): void {
		for (const pending of [...this.pendingEntities]) {
			this.submitEntity(pending, parent_id, inherit);
		}
	}

	/**
	 * Deletes an entity by id. If the id is a preliminary `new_*` id,
	 * it is removed from the local `pendingEntities` array;
	 * if its create is in flight, the delete is emitted once the real id arrived.
	 * Otherwise, a delete event is emitted to the backend,
	 * which then emits `deleted` to all clients (including this one)
	 * to trigger removal from the main `entities` array.
	 */
	deleteEntity(entityId: string): void {
		if (entityId.slice(0, 4) === 'new_') {
			this.discardPending(entityId);
		} else {
			this.client.emit('delete', entityId);
		}
	}

	bulkDelete(entityIds: string[]): void {
		const unsubmittedEntityIds = entityIds.filter((entityId) => entityId.slice(0, 4) === 'new_');
		unsubmittedEntityIds.forEach((entityId) => this.discardPending(entityId));
		const existingEntityIds = entityIds.filter((entityId) => entityId.slice(0, 4) !== 'new_');
		if (existingEntityIds.length > 0) this.client.emit('delete', existingEntityIds);
	}

	/** Remove a pending entity; if its create is in flight, delete it once it has its real id. */
	private discardPending(entityId: string): void {
		if (this.submittedEntities.some((submitted) => submitted.id === entityId)) {
			this.afterCreated(entityId, (id) => this.client.emit('delete', id));
		}
		this.removePending(entityId);
	}

	/**
	 * Run `action` with the real id once the create in flight for `submittedId` succeeded.
	 * Registered after the status listener of this class, so `replacePendingId` already ran.
	 * A failed create drops the action: its pending entity is submitted again as a new create.
	 */
	private afterCreated(submittedId: string, action: (id: string) => void): void {
		const onStatus = (status: SocketioStatus) => {
			if (!('submitted_id' in status) || status.submitted_id !== submittedId) return;
			this.client.off('status', onStatus);
			if ('success' in status) action(status.id);
		};
		this.client.on('status', onStatus);
	}

	/**
	 * Creates a hierarchy link between a child and a parent entity.
	 * If no parentId is provided, it defaults to the current `parentId` of this SocketIO instance (if any).
	 * The `inherit` flag indicates whether the child should inherit access policies from the parent.
	 * The optional `label` names the child within the parent.
	 * Reconciliation of the new hierarchy happens in the `status:linked` handler, which updates the local state based on server confirmation.
	 */
	link(
		childId: string,
		parentId: string = this.parentId ?? '',
		inherit?: boolean,
		label?: string | null
	): void {
		if (parentId) {
			const hierarchy: Hierarchy = {
				child_id: childId,
				parent_id: parentId || this.parentId || '', // in creating a link, this should never be empty, but we need to satisfy the type
				inherit: inherit ?? this.pendingSubmitOptions?.inherit,
				...(label ? { label } : {})
			};
			this.client.emit('link', hierarchy);
		}
		// Reconciliation happens in the `status:linked` handler.
	}

	/**
	 * Removes a hierarchy link between a child and a parent entity.
	 * If no parentId is provided, it defaults to the current `parentId`
	 * of this SocketIO instance (if any) or removes the child from all parents.
	 * Reconciliation of the removed hierarchy happens in the `status:unlinked`
	 * handler, which updates the local state based on server confirmation.
	 */
	unlink(childId: string, parentId: string = this.parentId ?? ''): void {
		if (parentId) {
			this.client.emit('unlink', { child_id: childId, parent_id: parentId });
		} else {
			throw new Error(
				"Parent ID must be provided either as an argument or as the EntityContainer's parentId property."
			);
		}
		// Reconciliation happens in the `status:unlinked` handler.
	}
	/**
	 * Updates the inherit flag and/or label of an existing hierarchy link.
	 * Reconciliation happens in the `status:link-updated` handler.
	 */
	changeLink(
		childId: string,
		parentId: string = this.parentId ?? '',
		changes: Pick<Hierarchy, 'inherit' | 'label'> = {}
	): void {
		if (parentId) {
			this.client.emit('changelink', { child_id: childId, parent_id: parentId, ...changes });
		}
	}

	/**
	 * Reorders a child within a parent, defaulting to the connection's parent.
	 * `before` and `after` require another child of that parent as the anchor.
	 */
	move(
		childId: string,
		position: 'before' | 'after' | 'start' | 'end',
		parentId: string = this.parentId ?? '',
		otherChildId?: string
	): void {
		if (!parentId) throw new Error('A parent ID is required to move a child.');
		if ((position === 'before' || position === 'after') && !otherChildId) {
			throw new Error('Another child ID is required for a before or after move.');
		}
		this.client.emit('move', {
			child_id: childId,
			parent_id: parentId,
			position,
			...(otherChildId ? { other_child_id: otherChildId } : {})
		});
	}

	/**
	 * Shares, updates access rights or removes sharing of an entity based on the provided access policy.
	 * The backend emits `status:shared` or `status:unshared` to all clients (including this one)
	 * to trigger re-reading of the entity and update of the local state based on server confirmation.
	 */
	shareEntity(accessPolicy: AccessPolicy): void {
		this.client.emit('share', accessPolicy);
	}

	/**
	 * Default Handlers for Receiving Events from the Server via Socket.IO
	 *
	 * Default receivers for socket events, can be used as-is or dissabled or overridden
	 * by providing a custom handler in the constructor config.
	 */
	handleTransferred(data: T): void {
		const existingIndex = this.entities.findIndex((entity) => entity.id === data.id);
		if (existingIndex > -1) {
			// Update existing entity in place
			this.entities[existingIndex] = { ...this.entities[existingIndex], ...data };
			this.accessPolicies[this.entities[existingIndex].id] = data.access_policies
				? data.access_policies
				: this.accessPolicies[this.entities[existingIndex].id];
			this.accessRights[this.entities[existingIndex].id] = data.access_right
				? data.access_right
				: this.accessRights[this.entities[existingIndex].id];
			this.hierarchies[this.entities[existingIndex].id] = data.hierarchies
				? data.hierarchies
				: this.hierarchies[this.entities[existingIndex].id];
		} else {
			// Add new entity at the beginning (most recent first);
			this.entities.unshift(data);
			this.accessPolicies[data.id] = data.access_policies ?? [];
			this.accessRights[data.id] = data.access_right ?? Action.READ;
			this.hierarchies[data.id] = data.hierarchies ?? [];
		}
	}

	handleDeleted(resource_id: string): void {
		const index = this.entities.findIndex((entity) => entity.id === resource_id);
		if (index > -1) this.entities.splice(index, 1);
		// remove from selections:
		for (const selectionName in this.selections) {
			this.selections[selectionName] = this.selections[selectionName].filter(
				(id) => id !== resource_id
			);
		}
		delete this.accessPolicies[resource_id];
		delete this.accessRights[resource_id];
		delete this.hierarchies[resource_id];
		const orphanedChildren: string[] = [];
		for (const childId in this.hierarchies) {
			const hierarchies = this.hierarchies[childId];
			const losesParent =
				this.parentId &&
				hierarchies.some(
					(hierarchy) => hierarchy.child_id === childId && hierarchy.parent_id === resource_id
				);
			this.hierarchies[childId] = this.hierarchies[childId].filter(
				(hierarchy) => hierarchy.parent_id !== resource_id && hierarchy.child_id !== resource_id
			);
			if (
				losesParent &&
				!this.hierarchies[childId].some((hierarchy) => hierarchy.child_id === childId)
			) {
				orphanedChildren.push(childId);
			}
		}
		for (const childId of orphanedChildren) this.handleDeleted(childId);
		// TBD: consider also removing from accessPolicies and accessRights, depending on the backend implementation and emitted data on delete.
	}

	handleStatus(status: SocketioStatus): void {
		if ('success' in status) {
			if (status.success === 'created') {
				// Move the pending draft and its metadata to the real server-assigned id.
				this.replacePendingId(status.submitted_id, status.id);
			} else if (status.success === 'shared' || status.success === 'unshared') {
				// The backend sends plain `shared`/`unshared` only to unscoped connections,
				// current holders and the sender; tree changes arrive as ancestor copies.
				if (this.parentId && status.ancestor_id === this.parentId) {
					this.revalidateSubscriptions();
				} else {
					this.client.emit('read', status.id);
				}
			} else if (
				!this.parentId &&
				(status.success === 'linked' ||
					status.success === 'link-updated' ||
					status.success === 'unlinked')
			) {
				this.applyUnscopedLinkStatus(status);
			} else if (status.success === 'linked') {
				// A new relationship can bring the entity into scope - read it then.
				if (this.isInCurrentAncestorScope(status) && !this.upsertLinkedEdge(status.id, status))
					this.client.emit('read', status.id);
			} else if (status.success === 'link-updated') {
				const held = this.hierarchies[status.id]?.some(
					(hierarchy) =>
						hierarchy.parent_id === status.parent_id && hierarchy.child_id === status.id
				);
				if (this.isInCurrentAncestorScope(status) && held) this.upsertLinkedEdge(status.id, status);
			} else if (status.success === 'moved') {
				// Re-read through authorization to refresh the changed relationship order.
				this.client.emit('read', status.id);
			} else if (status.success === 'unlinked') {
				if (this.isInCurrentAncestorScope(status)) {
					this.hierarchies[status.id] = this.hierarchies[status.id]?.filter(
						(h) => h.parent_id !== status.parent_id
					);
					if (
						this.parentId &&
						!this.hierarchies[status.id]?.some((h) => h.child_id === status.id)
					) {
						this.handleDeleted(status.id);
					} else {
						this.client.emit('read', status.id);
					}
				}
			}
		} else if ('error' in status && 'submitted_id' in status && status.submitted_id) {
			// A failed create: its pending entity can be submitted again.
			this.releaseSubmitted(status.submitted_id);
		}
		// TBD: consider handling status.error,
		// depending on the backend implementation and emitted data on error.
		// Maybe just console.logging for now?
	}
}
