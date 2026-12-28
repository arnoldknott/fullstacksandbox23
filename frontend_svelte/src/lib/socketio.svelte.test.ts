import { createServer, type Server as HttpServer } from 'node:http';
import type { AddressInfo } from 'node:net';

import { Server, type Socket as ServerSocket } from 'socket.io';
import { flushSync } from 'svelte';
import { afterAll, beforeAll, beforeEach, describe, expect, test, vi } from 'vitest';
import { WebSocketServer } from 'ws';

import { goto } from '$app/navigation';

import { Action } from './accessHandler';
import {
	SocketIO,
	type SocketioConfiguration,
	type SocketioConnection,
	type SocketioStatus
} from './socketio.svelte';
import type {
	AccessPolicy,
	AnyEntityExtended,
	DemoResource,
	DemoResourceExtended,
	MessageExtended
} from './types';

// #region: Setup Test Socketio Server

// Provide data for the mocked backendConfiguration. Port is filled in after the test server starts.
let backendConfig = vi.hoisted(() => ({
	backendFqdn: 'localhost',
	restApiPath: '/api/v1',
	websocketPath: '/ws/v1',
	socketIOPath: '/socketio/v1'
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/state', () => ({
	page: {
		data: {
			session: {
				sessionOwnerProvider: 'linkedin',
				currentUser: {
					azure_user_id: 'azure-id',
					linkedin_user_id: 'linkedin-id'
				}
			}
		}
	}
}));

vi.mock('svelte', async (importOriginal) => {
	const actual = await importOriginal<typeof import('svelte')>();
	return {
		...actual,
		getContext: vi.fn((key: unknown) =>
			key === 'backendAPIConfiguration' ? backendConfig : undefined
		)
	};
});

let httpServer: HttpServer;
let socketioServer: Server;
let serverSocket: ServerSocket;
let serverMessages: Array<{ event: string; data: unknown[] }> = [];
let rejectedSubscriptionIds: string[] = [];

beforeAll(async () => {
	httpServer = createServer();
	socketioServer = new Server(httpServer, {
		path: '/socketio/v1', // must match backendAPIConfiguration.socketIOPath
		wsEngine: WebSocketServer,
		cors: { origin: '*' }
	});

	// For debuging the connection - server can console.log an established connection:
	// socketioServer.of('/demo-resource').on('connection', () => {
	// 	// console.log('✅ Client connected');
	// });

	await new Promise<void>((resolve) => {
		httpServer.listen(() => {
			const { port } = httpServer.address() as AddressInfo;
			backendConfig = { ...backendConfig, backendFqdn: `localhost:${port}` };
			resolve();
		});
	});

	for (const namespace of ['/demo-resource', '/text', '/link', '/number', '/file', '/group']) {
		socketioServer.of(namespace).on('connection', async (socket) => {
			// console.log('✅ Client connected'); // your "life sign"
			serverSocket = await new Promise<ServerSocket>((resolve) => {
				resolve(socket);
			});
			serverSocket.emit('connection_ack', 'Connection established with test server');
			socket.on(
				'subscribe',
				(
					data: { entity_ids: string[] },
					acknowledge: (result: { subscribed: string[]; rejected: string[] }) => void
				) => {
					acknowledge({
						subscribed: data.entity_ids.filter((id) => !rejectedSubscriptionIds.includes(id)),
						rejected: data.entity_ids.filter((id) => rejectedSubscriptionIds.includes(id))
					});
				}
			);
			socket.onAny((event: string, ...data: unknown[]) => {
				// For debugging - server side logging of the received data:
				// console.log('Server received event:', event, 'with data:', data);
				serverMessages.push({ event, data });
			});
			// For debuging the connection - server can console.log a disconnect:
			// socket.on('disconnect', () => {
			// console.log('✅ Client disconnected'); // your "life sign"
			// });
		});
	}

	socketioServer.of('/authentication-expired').use((_socket, next) => {
		const error = new Error('Authentication expired.') as Error & {
			data?: { code: string };
		};
		error.data = { code: 'authentication-expired' };
		next(error);
	});
});

afterAll(() => {
	serverSocket.offAny();
	socketioServer.close();
	httpServer.close();
	// console.log('✅ Test server closed');
});

// #endregion: Setup Test Socketio Client

// #region: Setup Test Socketio Client

class SocketioClientHandler<T extends AnyEntityExtended = AnyEntityExtended> {
	connection: SocketioConnection;

	/** The client instance for this test socket */
	socketioClient!: SocketIO<T>;

	/** Cleanup function to disconnect the client and reset server messages */
	cleanup!: () => void;

	constructor(connection: SocketioConnection) {
		this.connection = connection;
	}

	static async create<T extends AnyEntityExtended = AnyEntityExtended>(
		connection: SocketioConnection,
		configuration: SocketioConfiguration<T> = {}
	): Promise<SocketioClientHandler<T>> {
		serverMessages = [];
		const testSocket = new SocketioClientHandler<T>(connection);

		testSocket.cleanup = $effect.root(() => {
			testSocket.socketioClient = new SocketIO(connection, configuration);
		});

		await new Promise<void>((resolve) => {
			testSocket.socketioClient.client.on('connection_ack', (_message: string) => {
				resolve();
			});
		});

		return testSocket;
	}

	disconnect(): void {
		this.socketioClient.client.disconnect();
		serverMessages = [];
		this.cleanup();
	}
}

// #endregion: Setup Test Socketio Client

describe('SocketIO for DemoResources', () => {
	let socketioClientHandler: SocketioClientHandler;
	let testSocketio: SocketIO<DemoResource>;
	const parentId = 'parent-from-describe';

	beforeEach(async () => {
		rejectedSubscriptionIds = [];
		vi.mocked(goto).mockClear();
		socketioClientHandler = await SocketioClientHandler.create<DemoResource>({
			namespace: '/demo-resource',
			sessionId: 'session-123',
			parentId: parentId
		});
		testSocketio = socketioClientHandler.socketioClient as SocketIO<DemoResource>;
		return () => {
			testSocketio.client.disconnect();
			serverMessages = [];
		};
	});

	// #region: Tests for constructor

	// - instantiation
	// - default handler behavior

	test('establishes a connection to the test server', async () => {
		expect(serverSocket.connected).toBe(true);
		expect(serverSocket.handshake.query['data-on-connect']).toBeUndefined();
	});

	test('submit-only connections skip answer transfer and subscriptions but can submit', async () => {
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{ namespace: '/demo-resource', parentId },
			{ submitOnly: true, template: { name: '' } }
		);
		try {
			const client = clientHandler.socketioClient;
			expect(serverSocket.handshake.query['data-on-connect']).toBe('false');
			expect(serverSocket.handshake.query['parent-id']).toBeUndefined();
			expect(client.client.listeners('transferred')).toHaveLength(0);
			expect(client.client.listeners('deleted')).toHaveLength(0);
			expect(serverMessages.filter((message) => message.event === 'subscribe')).toHaveLength(0);
			const pending = client.pendingEntities[0];
			pending.name = 'My contribution';
			client.submitEntity(pending, parentId, true);
			await vi.waitFor(() =>
				expect(serverMessages).toContainEqual({
					event: 'submit',
					data: [
						expect.objectContaining({
							parent_id: parentId,
							payload: expect.objectContaining({ name: 'My contribution' })
						})
					]
				})
			);
		} finally {
			clientHandler.disconnect();
		}
	});

	test('submit-only normalization leaves a frozen caller configuration unchanged', async () => {
		const transferred = vi.fn();
		const deleted = vi.fn();
		const configuration = Object.freeze({ submitOnly: true, transferred, deleted });
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{ namespace: '/demo-resource' },
			configuration
		);
		try {
			expect(configuration.transferred).toBe(transferred);
			expect(configuration.deleted).toBe(deleted);
			expect(clientHandler.socketioClient.client.listeners('transferred')).toHaveLength(0);
			expect(clientHandler.socketioClient.client.listeners('deleted')).toHaveLength(0);
		} finally {
			clientHandler.disconnect();
		}
	});

	test('redirects through provider-aware login when socket authentication must be renewed', async () => {
		let reauthenticationSocket!: SocketIO<DemoResource>;
		const cleanup = $effect.root(() => {
			reauthenticationSocket = new SocketIO({
				namespace: '/authentication-expired',
				sessionId: 'expired-session'
			});
		});

		await vi.waitFor(() =>
			expect(goto).toHaveBeenCalledWith(
				`/login/microsoft?target-url=${encodeURIComponent(window.location.href)}`
			)
		);
		cleanup();
		reauthenticationSocket.client.disconnect();
	});

	test('disconnects and reauthenticates on an established-socket expiry status', async () => {
		serverSocket.emit('status', { error: 'access', code: 'authentication-expired' });

		await vi.waitFor(() =>
			expect(goto).toHaveBeenCalledWith(
				`/login/microsoft?target-url=${encodeURIComponent(window.location.href)}`
			)
		);
		expect(testSocketio.client.connected).toBe(false);
	});

	test('reauthenticates from the current page when ticket acquisition rejects expired credentials', async () => {
		vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
		let socket!: SocketIO<DemoResource>;
		const cleanup = $effect.root(() => {
			socket = new SocketIO({ namespace: '/demo-resource', sessionId: 'expired-session' });
		});
		try {
			await vi.waitFor(() =>
				expect(goto).toHaveBeenCalledWith(
					`/login/microsoft?target-url=${encodeURIComponent(window.location.href)}`
				)
			);
			expect(socket.client.connected).toBe(false);
		} finally {
			socket.client.disconnect();
			cleanup();
			vi.unstubAllGlobals();
		}
	});

	test('preseeds entities and subscribes in bounded batches with the snapshot cursor', async () => {
		const entities = Array.from({ length: 510 }, (_, index) => ({
			id: `00000000-0000-4000-8000-${index.toString().padStart(12, '0')}`,
			name: `resource-${index}`,
			access_right: index === 0 ? Action.OWN : Action.READ
		})) as DemoResource[];
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{
				namespace: '/demo-resource',
				sessionId: 'session-123'
			},
			{ snapshot: { entities, cursor: 42 } }
		);

		expect(clientHandler.socketioClient.entities).toEqual(entities);
		expect(serverSocket.handshake.query['data-on-connect']).toBe('false');
		expect(clientHandler.socketioClient.accessRights[entities[0].id]).toBe(Action.OWN);
		await vi.waitFor(() => {
			const subscriptions = serverMessages.filter((message) => message.event === 'subscribe');
			expect(subscriptions).toHaveLength(2);
			expect(subscriptions[0].data[0]).toEqual({
				entity_ids: entities.slice(0, 500).map((entity) => entity.id)
			});
			expect(subscriptions[1].data[0]).toEqual({
				entity_ids: entities.slice(500).map((entity) => entity.id),
				cursor: 42
			});
		});

		clientHandler.disconnect();
	});

	test.each(['shared', 'unshared'] as const)(
		'reconciles snapshot policies after a %s confirmation',
		async (success) => {
			const initialPolicy: AccessPolicy = {
				resource_id: 'seed',
				identity_id: 'group-1',
				action: Action.READ
			};
			const clientHandler = await SocketioClientHandler.create<DemoResourceExtended>(
				{
					namespace: '/demo-resource',
					sessionId: 'session-123',
					queryParams: { 'request-access-data': true }
				},
				{
					snapshot: {
						entities: [{ id: 'seed', name: 'seed', access_policies: [initialPolicy] }],
						cursor: 42
					}
				}
			);
			const client = clientHandler.socketioClient;
			expect(client.accessPolicies.seed).toEqual([initialPolicy]);
			const policies = success === 'shared' ? [{ ...initialPolicy, action: Action.WRITE }] : [];
			serverSocket.once('read', (id: string) => {
				serverSocket.emit('transferred', { id, access_policies: policies });
			});
			serverSocket.emit('status', { success, id: 'seed' });
			await vi.waitFor(() => {
				expect(client.accessPolicies.seed).toEqual(policies);
			});
			clientHandler.disconnect();
		}
	);

	test('reports entity ids rejected by the subscription acknowledgement', async () => {
		const rejectedId = '00000000-0000-4000-8000-000000000001';
		rejectedSubscriptionIds = [rejectedId];
		const status = vi.fn();
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{
				namespace: '/demo-resource',
				sessionId: 'session-123'
			},
			{
				snapshot: { entities: [{ id: rejectedId, name: 'rejected' }], cursor: 42 },
				status
			}
		);

		await vi.waitFor(() => {
			expect(status).toHaveBeenCalledWith({
				error: 'other',
				detail: `Subscription rejected for entity ids: ${rejectedId}`
			});
			expect(clientHandler.socketioClient.entities).toEqual([]);
		});

		clientHandler.disconnect();
	});

	test('revalidates held subscriptions after an ancestor access change', async () => {
		const keptId = '00000000-0000-4000-8000-000000000001';
		const revokedId = '00000000-0000-4000-8000-000000000002';
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{ namespace: '/demo-resource', sessionId: 'session-123', parentId },
			{
				snapshot: {
					entities: [
						{ id: keptId, name: 'kept' },
						{ id: revokedId, name: 'revoked' }
					],
					cursor: 42
				}
			}
		);
		try {
			await vi.waitFor(() =>
				expect(serverMessages.filter((message) => message.event === 'subscribe')).toHaveLength(1)
			);
			rejectedSubscriptionIds = [revokedId];
			serverSocket.emit('status', {
				success: 'unshared',
				id: parentId,
				ancestor_id: parentId
			});

			await vi.waitFor(() => {
				expect(clientHandler.socketioClient.entities.map((entity) => entity.id)).toEqual([keptId]);
				const subscriptions = serverMessages.filter((message) => message.event === 'subscribe');
				expect(subscriptions).toHaveLength(2);
				expect(subscriptions[1].data[0]).toEqual({ entity_ids: [keptId, revokedId] });
			});
		} finally {
			clientHandler.disconnect();
		}
	});

	test('subscribes with the cursor when the snapshot is empty', async () => {
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{
				namespace: '/demo-resource',
				sessionId: 'session-123'
			},
			{ snapshot: { entities: [], cursor: 42 } }
		);

		await vi.waitFor(() => {
			expect(serverMessages.find((message) => message.event === 'subscribe')?.data[0]).toEqual({
				entity_ids: [],
				cursor: 42
			});
		});

		clientHandler.disconnect();
	});

	test('resubscribes with the snapshot cursor after reconnecting', async () => {
		const entity = {
			id: '00000000-0000-4000-8000-000000000001',
			name: 'resource'
		} as DemoResource;
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{ namespace: '/demo-resource', sessionId: 'session-123' },
			{ snapshot: { entities: [entity], cursor: 42 } }
		);
		await vi.waitFor(() =>
			expect(serverMessages.filter((message) => message.event === 'subscribe')).toHaveLength(1)
		);

		clientHandler.socketioClient.client.disconnect().connect();

		await vi.waitFor(() => {
			const subscriptions = serverMessages.filter((message) => message.event === 'subscribe');
			expect(subscriptions).toHaveLength(2);
			expect(subscriptions[1].data[0]).toEqual({ entity_ids: [entity.id], cursor: 42 });
		});
		expect(clientHandler.socketioClient.entities).toEqual([entity]);
		clientHandler.disconnect();
	});

	test('uses default handlers when no overrides are provided', async () => {
		const emitSpy = vi.spyOn(testSocketio.client, 'emit');

		// Seed one entity so deleted/status behavior is observable
		testSocketio.entities = [{ id: 'seed', name: 'seed' } as never];

		// 1) transferred default handler should add/update entities
		serverSocket.emit('transferred', { id: 'srv-1', name: 'from server' });
		await vi.waitFor(() => {
			expect(testSocketio.entities.map((e) => e.id)).toContain('srv-1');
		});

		// 2) deleted default handler should remove entity by id
		serverSocket.emit('deleted', 'srv-1');
		await vi.waitFor(() => {
			expect(testSocketio.entities.map((e) => e.id)).not.toContain('srv-1');
		});

		// 3) status default handler should trigger read on shared/unshared
		serverSocket.emit('status', { success: 'shared', id: 'seed' });
		await vi.waitFor(() => {
			expect(emitSpy).toHaveBeenCalledWith('read', 'seed');
		});
	});

	test('disables  default handlers when specified in options', async () => {
		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{
				namespace: '/demo-resource',
				sessionId: 'session-123'
			},
			{
				transferred: false,
				deleted: false,
				status: false
			}
		);
		const testClientWithDefaultHandlersDisabled = clientHandler.socketioClient;

		const emitSpy = vi.spyOn(testClientWithDefaultHandlersDisabled.client, 'emit');
		// Seed one entity so deleted/status behavior is observable
		testClientWithDefaultHandlersDisabled.entities = [{ id: 'seed', name: 'seed' } as never];

		// transferred handler should be overridden to do nothing
		serverSocket.emit('transferred', { id: 'srv-1', name: 'from server' });
		await vi.waitFor(() => {
			expect(testClientWithDefaultHandlersDisabled.entities.map((e) => e.id)).not.toContain(
				'srv-1'
			);
		});

		// deleted handler should be overridden to do nothing
		serverSocket.emit('deleted', 'seed');
		await vi.waitFor(() => {
			expect(testClientWithDefaultHandlersDisabled.entities.map((e) => e.id)).toContain('seed');
		});

		// status handler should be overridden to do nothing
		serverSocket.emit('status', { success: 'shared', id: 'seed' });
		await vi.waitFor(() => {
			expect(emitSpy).not.toHaveBeenCalledWith('read', 'seed');
		});

		clientHandler.disconnect();
	});

	test('overrides default handlers with custom implementations', async () => {
		const overridesCalled = {
			transferred: false as boolean | DemoResource,
			deleted: false as boolean | string,
			status: false as boolean | SocketioStatus
		};

		const clientHandler = await SocketioClientHandler.create<DemoResource>(
			{
				namespace: '/demo-resource',
				sessionId: 'session-123'
			},
			{
				transferred: (data) => {
					overridesCalled.transferred = data;
				},
				deleted: (id) => {
					overridesCalled.deleted = id;
				},
				status: (status) => {
					overridesCalled.status = status;
				}
			}
		);

		serverSocket.emit('transferred', { id: 'srv-1', name: 'from server' });
		await vi.waitFor(() => {
			expect(overridesCalled.transferred).toEqual({ id: 'srv-1', name: 'from server' });
		});
		expect(overridesCalled.transferred).toEqual({ id: 'srv-1', name: 'from server' });

		serverSocket.emit('deleted', 'srv-1');
		await vi.waitFor(() => {
			expect(overridesCalled.deleted).toEqual('srv-1');
		});

		const status = { success: 'shared', id: 'srv-1' } as SocketioStatus;
		serverSocket.emit('status', status);
		await vi.waitFor(() => {
			expect(overridesCalled.status).toEqual(status);
		});

		clientHandler.disconnect();
	});

	test('server receives submit emissions', async () => {
		testSocketio.submitEntity({ id: 'abc', name: 'x' } as never);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [expect.objectContaining({ payload: { id: 'abc', name: 'x' } })]
		});
	});

	test('stores entities sent by the server', async () => {
		serverSocket.emit('transferred', { id: 'srv-1', name: 'from server' });

		await vi.waitFor(() => {
			expect(testSocketio.entities.map((e) => e.id)).toContain('srv-1');
			expect(testSocketio.entities.map((e) => e.name)).toContain('from server');
		});
	});

	// #endregion: Tests for constructor

	// #region: Tests for Event Emitters:

	test('submitEntity emits "submit" event with correct payload', async () => {
		testSocketio.submitEntity({ id: 'abc', name: 'x' } as never);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [expect.objectContaining({ payload: { id: 'abc', name: 'x' } })]
		});
	});

	const recursiveRelationships = {
		presentations: [],
		text_parents: [],
		number_parents: [],
		text_children: [],
		number_children: []
	};

	test.each([
		{
			namespace: '/text',
			fields: { content: 'Example', confidential: 'private' },
			relationships: {
				...recursiveRelationships,
				link_children: [{ id: 'link-1', url: 'https://example.com' }]
			}
		},
		{
			namespace: '/link',
			fields: { url: 'https://example.com' },
			relationships: { text_parents: [{ id: 'text-1', content: 'Example' }] }
		},
		{ namespace: '/number', fields: { value: 42 }, relationships: recursiveRelationships },
		{
			namespace: '/file',
			fields: { name: 'report.pdf', category: null, language: 'en' },
			relationships: {
				...recursiveRelationships,
				media_type: 'application/pdf',
				size: 512,
				link_parents: [],
				link_children: [],
				file_parents: [],
				file_children: []
			}
		},
		{
			namespace: '/group',
			fields: { name: 'Group' },
			relationships: { users: [], parent_groups: [], child_groups: [] }
		}
	])(
		'submits editable $namespace fields without read-only metadata or relationships',
		async ({ namespace, fields, relationships }) => {
			const handler = await SocketioClientHandler.create({ namespace });
			try {
				const client = handler.socketioClient;
				for (const id of ['new_draft', 'existing-id']) {
					const entity = {
						id,
						...fields,
						access_right: Action.OWN,
						access_policies: [],
						hierarchies: [],
						creation_date: new Date(),
						last_modified_date: new Date(),
						...relationships
					};
					client.submitEntity(entity);
					await vi.waitFor(() =>
						expect(serverMessages).toContainEqual({
							event: 'submit',
							data: [expect.objectContaining({ payload: { id, ...fields } })]
						})
					);
					expect(entity.access_right).toBe(Action.OWN);
					expect(entity).toMatchObject(relationships);
				}
			} finally {
				handler.disconnect();
			}
		}
	);

	test('submits a relationship label beside the resource payload for the specified parent', async () => {
		const entity: DemoResource = { id: 'new_labeled', name: 'Labeled resource' };
		testSocketio.submitEntity(entity, 'parent-1', true, 'heading');

		await vi.waitFor(() => {
			expect(serverMessages).toContainEqual({
				event: 'submit',
				data: [
					{
						payload: entity,
						parent_id: 'parent-1',
						inherit: true,
						label: 'heading'
					}
				]
			});
		});
		expect(entity).not.toHaveProperty('label');
	});

	test('rejects a relationship label without a parent before submitting', () => {
		expect(() =>
			testSocketio.submitEntity(
				{ id: 'new_labeled', name: 'Resource' },
				undefined,
				false,
				'heading'
			)
		).toThrow('A relationship label requires a parent.');
		expect(serverMessages).toEqual([]);
	});

	test('submitEntity auto-submits pending entity when pendingTemplate is set and no entity is provided for submission', async () => {
		testSocketio.pendingTemplate = { name: 'pending' };
		testSocketio.createPending() as DemoResource; // Create a pending entity to trigger auto-submit
		testSocketio.createPending = vi.fn(testSocketio.createPending); // Spy on createPending to verify it's called

		testSocketio.submitEntity();

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [expect.objectContaining({ payload: expect.objectContaining({ name: 'pending' }) })]
		});
		expect(testSocketio.createPending).toHaveBeenCalledTimes(1);
	});

	test('submitEntity does not auto-submit when pendingTemplate is set but an entity is provided for submission', async () => {
		testSocketio.pendingTemplate = { name: 'pending' };

		testSocketio.submitEntity({ id: 'abc', name: 'x' } as never);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [expect.objectContaining({ payload: { id: 'abc', name: 'x' } })]
		});
		expect(serverMessages).not.toContainEqual({
			event: 'submit',
			data: [expect.objectContaining({ payload: expect.objectContaining({ name: 'pending' }) })]
		});
	});

	test('submits access policies and hierarchies when submitting a new entity', async () => {
		const newEntity = { id: 'new_123', name: 'new entity' } as DemoResource;
		testSocketio.entities = [newEntity];

		const accessPolicy: AccessPolicy = {
			resource_id: newEntity.id,
			identity_id: 'identity-1',
			action: Action.READ
		};
		testSocketio.addPendingAccessPolicy(newEntity.id, accessPolicy);

		const hierarchy = { child_id: newEntity.id, parent_id: 'parent-1', order: 1 } as never;
		testSocketio.addPendingHierarchy(newEntity.id, hierarchy);

		testSocketio.submitEntity(newEntity);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [
				expect.objectContaining({
					payload: expect.objectContaining({ id: 'new_123', name: 'new entity' }),
					access_policies: expect.arrayContaining([
						expect.objectContaining({
							resource_id: 'new_123',
							identity_id: 'identity-1',
							action: Action.READ
						})
					]),
					hierarchies: expect.arrayContaining([
						expect.objectContaining({
							child_id: 'new_123',
							parent_id: 'parent-1',
							order: 1
						})
					])
				})
			]
		});
	});

	test('submitBulk emits "submit" event with correct payload', async () => {
		testSocketio.pendingTemplate = { name: 'bulk pending' };
		testSocketio.createPending() as DemoResource;
		testSocketio.createPending() as DemoResource;

		testSocketio.submitBulk();

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(2);
			expect(serverMessages).toContainEqual({
				event: 'submit',
				data: [
					expect.objectContaining({ payload: expect.objectContaining({ name: 'bulk pending' }) })
				]
			});
		});
		expect(serverMessages).toContainEqual({
			event: 'submit',
			data: [
				expect.objectContaining({ payload: expect.objectContaining({ name: 'bulk pending' }) })
			]
		});
	});

	test('deleteEntity emits "delete" event with correct payload', async () => {
		testSocketio.deleteEntity('abc');

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'delete',
			data: ['abc']
		});
	});

	test('bulkDelete removes unsubmitted entities locally and emits existing ids in one event', async () => {
		testSocketio.pendingEntities = [
			{ id: 'new_delete-me', name: 'delete me' } as DemoResource,
			{ id: 'new_keep-me', name: 'keep me' } as DemoResource
		];

		testSocketio.bulkDelete(['new_delete-me', 'existing-1', 'existing-2']);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(testSocketio.pendingEntities.map((entity) => entity.id)).toEqual(['new_keep-me']);
		expect(serverMessages).toEqual([
			{
				event: 'delete',
				data: [['existing-1', 'existing-2']]
			}
		]);
	});

	test('bulkDelete does not emit when all entities are unsubmitted', () => {
		testSocketio.pendingEntities = [
			{ id: 'new_first', name: 'first' } as DemoResource,
			{ id: 'new_second', name: 'second' } as DemoResource
		];

		testSocketio.bulkDelete(['new_first', 'new_second']);

		expect(testSocketio.pendingEntities).toEqual([]);
		expect(serverMessages).toEqual([]);
	});

	test('link emits "link" event with correct payload', async () => {
		testSocketio.link('child-1', 'parent-1', true);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'link',
			data: [
				expect.objectContaining({
					child_id: 'child-1',
					parent_id: 'parent-1',
					inherit: true
				})
			]
		});
	});

	test('unlink emits "unlink" event with correct payload', async () => {
		testSocketio.unlink('child-1', 'parent-1');

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'unlink',
			data: [
				expect.objectContaining({
					child_id: 'child-1',
					parent_id: 'parent-1'
				})
			]
		});
	});

	test('changeLink emits "changelink" event with correct payload', async () => {
		testSocketio.changeLink('child-1', 'parent-2', { inherit: false, label: 'Opening' });

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'changelink',
			data: [
				expect.objectContaining({
					child_id: 'child-1',
					parent_id: 'parent-2',
					inherit: false,
					label: 'Opening'
				})
			]
		});
	});

	test('move emits the parent, child, position, and optional anchor', async () => {
		testSocketio.move('child-1', 'before', 'parent-1', 'other-child');
		testSocketio.move('child-1', 'end');

		await vi.waitFor(() => expect(serverMessages).toHaveLength(2));
		expect(serverMessages).toEqual([
			{
				event: 'move',
				data: [
					{
						child_id: 'child-1',
						parent_id: 'parent-1',
						position: 'before',
						other_child_id: 'other-child'
					}
				]
			},
			{
				event: 'move',
				data: [{ child_id: 'child-1', parent_id: parentId, position: 'end' }]
			}
		]);
	});

	test('move rejects missing parent or anchor without emitting', () => {
		expect(() => testSocketio.move('child-1', 'end', '')).toThrow('parent ID');
		expect(() => testSocketio.move('child-1', 'after')).toThrow('Another child ID');
		expect(serverMessages).toEqual([]);
	});

	test('shareEntity emits "share" event with correct payload', async () => {
		const accessPolicy = { resource_id: 'resource-1', identity_id: 'identity-1' } as AccessPolicy;
		testSocketio.shareEntity(accessPolicy);

		await vi.waitFor(() => {
			expect(serverMessages.length).toBe(1);
		});

		expect(serverMessages).toContainEqual({
			event: 'share',
			data: [
				expect.objectContaining({
					resource_id: 'resource-1',
					identity_id: 'identity-1'
				})
			]
		});
	});
	// #endregion: Tests for Event Emitters

	// #region Tests for Event Handlers:

	test('reorders declaration paragraphs when live confidential updates carry modification dates', async () => {
		const paragraphs = JSON.parse(
			JSON.stringify([
				{
					id: 'first',
					content: 'First paragraph',
					confidential: '',
					language: 'en',
					creation_date: new Date('2026-12-01T10:00:00Z'),
					last_modified_date: new Date('2026-12-01T11:00:00Z')
				},
				{
					id: 'second',
					content: 'Second paragraph',
					confidential: '',
					language: 'en',
					creation_date: new Date('2026-12-01T09:00:00Z'),
					last_modified_date: new Date('2026-12-01T12:00:00Z')
				}
			])
		) as MessageExtended[];
		const connection = await SocketioClientHandler.create<MessageExtended>(
			{ namespace: '/demo-resource' },
			{ snapshot: { entities: paragraphs, cursor: 42 } }
		);
		const client = connection.socketioClient;
		const cleanupSelection = $effect.root(() => {
			client.createSortedSelection('declaration', 'last_modified_date', true);
		});
		try {
			flushSync();
			expect(client.getSelectedEntities('declaration').map((entity) => entity.id)).toEqual([
				'first',
				'second'
			]);
			serverSocket.emit('transferred', {
				id: 'first',
				confidential: 'Alex',
				last_modified_date: '2026-12-01T13:00:00.000Z'
			});
			await vi.waitFor(() => {
				expect(client.getSelectedEntities('declaration').map((entity) => entity.id)).toEqual([
					'second',
					'first'
				]);
			});
			expect(client.entities.find((entity) => entity.id === 'first')?.confidential).toBe('Alex');
			serverSocket.emit('transferred', {
				id: 'second',
				confidential: '',
				last_modified_date: '2026-12-01T14:00:00.000Z'
			});
			await vi.waitFor(() => {
				expect(client.getSelectedEntities('declaration').map((entity) => entity.id)).toEqual([
					'first',
					'second'
				]);
			});
		} finally {
			cleanupSelection();
			connection.disconnect();
		}
	});

	test('handleTransferred adds entity in state', async () => {
		const transferredEntity = { id: 'srv-1', name: 'from server' } as DemoResource;
		testSocketio.handleTransferred(transferredEntity);

		await vi.waitFor(() => {
			expect(testSocketio.entities.map((e) => e.id)).toContain('srv-1');
			expect(testSocketio.entities.map((e) => e.name)).toContain('from server');
		});
	});

	test('handleTransferred updates existing entity in state', async () => {
		const initialEntity = { id: 'srv-1', name: 'initial' } as DemoResource;
		testSocketio.entities = [initialEntity];

		const updatedEntity = { id: 'srv-1', name: 'updated from server' } as DemoResource;
		testSocketio.handleTransferred(updatedEntity);
		await vi.waitFor(() => {
			expect(testSocketio.entities.length).toBe(1);
			expect(testSocketio.entities[0].id).toBe('srv-1');
			expect(testSocketio.entities[0].name).toBe('updated from server');
		});
	});

	test('handleDeleted removes entity from state', async () => {
		const entityToDelete = { id: 'srv-1', name: 'to be deleted' } as DemoResource;
		testSocketio.entities = [entityToDelete];

		testSocketio.handleDeleted('srv-1');
		await vi.waitFor(() => {
			expect(testSocketio.entities.map((e) => e.id)).not.toContain('srv-1');
		});
	});

	test('handleStatus for "success:created" moves a submitted draft to the entities with its real id', async () => {
		testSocketio.pendingEntities = [{ id: 'new_pending', name: 'pending' } as DemoResource];
		const draft = testSocketio.pendingEntities[0];

		testSocketio.submitEntity(draft);
		expect(testSocketio.pendingEntities).toEqual([]);
		expect(testSocketio.submittedEntities).toEqual([draft]);
		serverSocket.emit('status', { success: 'created', id: 'srv-1', submitted_id: 'new_pending' });

		await vi.waitFor(() => {
			expect(testSocketio.entities).toEqual([{ id: 'srv-1', name: 'pending' }]);
			expect(testSocketio.entities[0]).toBe(draft);
			expect(testSocketio.submittedEntities).toEqual([]);
			expect(testSocketio.pendingEntities).toEqual([]);
		});
	});

	test('a draft submitted again before its "created" status is created once, then updated with its latest content', async () => {
		testSocketio.pendingEntities = [{ id: 'new_twice', name: 'first' } as DemoResource];
		const draft = testSocketio.pendingEntities[0];

		testSocketio.submitEntity(draft);
		draft.name = 'second';
		testSocketio.submitEntity(draft);
		expect(testSocketio.submittedEntities).toEqual([draft]);
		serverSocket.emit('status', { success: 'created', id: 'srv-1', submitted_id: 'new_twice' });

		await vi.waitFor(() => expect(serverMessages.length).toBe(2));
		expect(
			serverMessages.map((message) => (message.data[0] as { payload: object }).payload)
		).toEqual([
			{ id: 'new_twice', name: 'first' },
			{ id: 'srv-1', name: 'second' }
		]);
	});

	test('a draft deleted before its "created" status is deleted once it has its id', async () => {
		testSocketio.pendingEntities = [{ id: 'new_gone', name: 'gone' } as DemoResource];

		testSocketio.submitEntity(testSocketio.pendingEntities[0]);
		testSocketio.deleteEntity('new_gone');
		expect(testSocketio.pendingEntities).toEqual([]);
		expect(testSocketio.submittedEntities).toEqual([]);
		serverSocket.emit('status', { success: 'created', id: 'srv-1', submitted_id: 'new_gone' });

		await vi.waitFor(() => expect(serverMessages.length).toBe(2));
		expect(serverMessages[1]).toEqual({ event: 'delete', data: ['srv-1'] });
		expect(testSocketio.entities).toEqual([]);
	});

	test('a draft submitted again and then deleted before its "created" status is only deleted', async () => {
		testSocketio.pendingEntities = [{ id: 'new_both', name: 'both' } as DemoResource];
		const draft = testSocketio.pendingEntities[0];

		testSocketio.submitEntity(draft);
		testSocketio.submitEntity(draft);
		testSocketio.deleteEntity('new_both');
		serverSocket.emit('status', { success: 'created', id: 'srv-1', submitted_id: 'new_both' });

		await vi.waitFor(() => expect(serverMessages.length).toBe(2));
		expect(serverMessages[1]).toEqual({ event: 'delete', data: ['srv-1'] });
		expect(testSocketio.submittedEntities).toEqual([]);
	});

	test('an error status naming a failed create releases only that draft', async () => {
		testSocketio.pendingEntities = [
			{ id: 'new_retry', name: 'retry' } as DemoResource,
			{ id: 'new_other', name: 'other' } as DemoResource
		];
		const [draft, otherDraft] = testSocketio.pendingEntities;
		testSocketio.submitEntity(draft);
		testSocketio.submitEntity(otherDraft);
		// Registered after the SocketIO listener, so they resolve once the status was handled:
		let statusHandled = new Promise((resolve) => testSocketio.client.once('status', resolve));
		serverSocket.emit('status', { error: 'other', detail: 'failed' });
		await statusHandled;
		expect(testSocketio.submittedEntities.map((entity) => entity.id)).toEqual([
			'new_retry',
			'new_other'
		]);
		statusHandled = new Promise((resolve) => testSocketio.client.once('status', resolve));
		serverSocket.emit('status', { error: 'other', detail: 'failed', submitted_id: 'new_retry' });
		await statusHandled;
		expect(testSocketio.pendingEntities).toEqual([draft]);
		expect(testSocketio.submittedEntities).toEqual([otherDraft]);

		testSocketio.submitEntity(draft);
		testSocketio.submitEntity(otherDraft);

		await vi.waitFor(() => expect(serverMessages.length).toBe(3));
		expect(serverMessages[2]).toEqual(serverMessages[0]);
	});

	test('handleStatus for "success:created" moves pending access policies and hierarchies to the real id', async () => {
		testSocketio.pendingEntities = [{ id: 'new_1', name: 'pending' } as DemoResource];
		testSocketio.addPendingAccessPolicy('new_1', {
			identity_id: 'user-2',
			action: Action.READ,
			public: false
		});
		testSocketio.addPendingHierarchy('new_1', { parent_id: 'parent-1', inherit: false });
		testSocketio.addPendingHierarchy('new_1', { parent_id: 'new_1', child_id: 'child-1' });

		serverSocket.emit('status', { success: 'created', id: 'srv-1', submitted_id: 'new_1' });

		await vi.waitFor(() => {
			expect(testSocketio.accessPolicies).toEqual({
				'srv-1': [
					{ resource_id: 'srv-1', identity_id: 'user-2', action: Action.READ, public: false }
				]
			});
			expect(testSocketio.hierarchies).toEqual({
				'srv-1': [
					{ parent_id: 'parent-1', child_id: 'srv-1', inherit: false },
					{ parent_id: 'srv-1', child_id: 'child-1' }
				]
			});
		});
	});

	test.each(['shared', 'unshared'] as const)(
		'handleStatus for "success:%s" without ancestor_id triggers read',
		async (success) => {
			serverSocket.emit('status', { success, id: 'srv-1' });

			await vi.waitFor(() => {
				expect(serverMessages[0]).toEqual({ event: 'read', data: ['srv-1'] });
			});
		}
	);

	test('connection without parent-id reads shared entities it does not hold yet', async () => {
		const clientHandler = await SocketioClientHandler.create<DemoResource>({
			namespace: '/demo-resource',
			sessionId: 'session-123'
		});
		const emitSpy = vi.spyOn(clientHandler.socketioClient.client, 'emit');

		serverSocket.emit('status', { success: 'shared', id: 'new-public' });

		await vi.waitFor(() => {
			expect(emitSpy).toHaveBeenCalledWith('read', 'new-public');
		});

		clientHandler.disconnect();
	});

	test('updates an existing relationship and its label from a linked status without an extra read', async () => {
		testSocketio.hierarchies = {
			'child-1': [
				{
					child_id: 'child-1',
					parent_id: 'parent-from-describe',
					inherit: false,
					order: 0,
					label: 'existing-label'
				}
			]
		};
		const emitSpy = vi.spyOn(testSocketio.client, 'emit');
		serverSocket.emit('status', {
			success: 'linked',
			id: 'child-1',
			parent_id: 'parent-from-describe',
			inherit: true,
			label: 'new-label',
			order: 0
		});

		await vi.waitFor(() => {
			expect(Object.keys(testSocketio.hierarchies).length).toBe(1);
			expect(testSocketio.hierarchies['child-1'].length).toBe(1);
			expect(testSocketio.hierarchies['child-1']).toEqual([
				{
					child_id: 'child-1',
					parent_id: 'parent-from-describe',
					inherit: true,
					order: 0,
					label: 'new-label'
				}
			]);
			expect(emitSpy).not.toHaveBeenCalledWith('read', 'child-1');
		});
	});

	test('handleStatus for "success:linked" and no existing hierarchy adds the hierarchy and triggers read for the child entity', async () => {
		serverSocket.emit('status', {
			success: 'linked',
			id: 'child-1',
			parent_id: 'parent-from-describe',
			inherit: true,
			label: 'answer'
		});

		await vi.waitFor(() => {
			expect(testSocketio.hierarchies['child-1']).toEqual([
				{ child_id: 'child-1', parent_id: 'parent-from-describe', inherit: true, label: 'answer' }
			]);
			expect(serverMessages.length).toBe(1);
			expect(serverMessages[0]).toEqual({ event: 'read', data: ['child-1'] });
		});
	});

	test('handles a link notification from a deeper generation in the current ancestor scope', async () => {
		testSocketio.handleStatus({
			success: 'linked',
			id: 'grandchild-1',
			parent_id: 'child-1',
			ancestor_id: parentId,
			inherit: true,
			label: null,
			order: 2
		});

		await vi.waitFor(() => {
			expect(testSocketio.hierarchies['grandchild-1']).toEqual([
				{
					child_id: 'grandchild-1',
					parent_id: 'child-1',
					inherit: true,
					label: null,
					order: 2
				}
			]);
			expect(serverMessages).toContainEqual({
				event: 'read',
				data: ['grandchild-1']
			});
		});
	});

	test('handleStatus for "success:linked" from another parent, than the classes parent-id does not get added to hierarchies', async () => {
		serverSocket.emit('status', {
			success: 'linked',
			id: 'child-1',
			parent_id: 'other-parent',
			inherit: true,
			order: 0
		});

		const emitSpy = vi.spyOn(testSocketio.client, 'emit');

		await vi.waitFor(() => {
			expect(Object.keys(testSocketio.hierarchies).length).toBe(0);
			expect(emitSpy).not.toHaveBeenCalledWith('read', 'child-1');
		});
	});

	test('updates a relationship label from the status for the current parent without a read', async () => {
		const handler = await SocketioClientHandler.create<DemoResource>({
			namespace: '/demo-resource',
			parentId
		});
		try {
			const client = handler.socketioClient;
			client.entities = [{ id: 'child-1', name: 'Child' } as DemoResource];
			client.hierarchies = {
				'child-1': [{ child_id: 'child-1', parent_id: parentId, inherit: true, label: 'old-label' }]
			};
			const emitSpy = vi.spyOn(client.client, 'emit');
			serverSocket.emit('status', {
				success: 'link-updated',
				id: 'child-1',
				child_id: 'child-1',
				parent_id: parentId,
				inherit: true,
				label: 'new-label'
			});

			await vi.waitFor(() => expect(client.hierarchies['child-1'][0].label).toBe('new-label'));
			expect(emitSpy).not.toHaveBeenCalledWith('read', 'child-1');
		} finally {
			handler.disconnect();
		}
	});

	test('does not re-read a child for a relationship update under another parent', async () => {
		const handler = await SocketioClientHandler.create<DemoResource>({
			namespace: '/demo-resource',
			parentId
		});
		try {
			const client = handler.socketioClient;
			const emitSpy = vi.spyOn(client.client, 'emit');
			const received = new Promise<void>((resolve) =>
				client.client.once('status', () => resolve())
			);
			serverSocket.emit('status', {
				success: 'link-updated',
				id: 'child-1',
				child_id: 'child-1',
				parent_id: 'other-parent'
			});
			await received;
			expect(emitSpy).not.toHaveBeenCalledWith('read', 'child-1');
		} finally {
			handler.disconnect();
		}
	});

	test('reconciles the order from the authorized read after a reorder notification', async () => {
		const id = 'child-1';
		const edge = { child_id: id, parent_id: parentId, inherit: true, order: 1 };
		testSocketio.entities = [{ id, name: 'Child' } as DemoResource];
		testSocketio.hierarchies = { [id]: [edge] };
		serverSocket.once('read', (resourceId: string) => {
			serverSocket.emit('transferred', { id: resourceId, hierarchies: [{ ...edge, order: 2 }] });
		});
		serverSocket.emit('status', { success: 'moved', id });

		await vi.waitFor(() => expect(testSocketio.hierarchies[id][0].order).toBe(2));
	});

	test('unlinked removes only the matching hierarchy and re-reads a still-linked child', async () => {
		testSocketio.hierarchies = {
			'child-1': [
				{ child_id: 'child-1', parent_id: 'parent-from-describe', inherit: true },
				{ child_id: 'child-1', parent_id: 'other-parent', inherit: true }
			]
		};

		serverSocket.emit('status', {
			success: 'unlinked',
			id: 'child-1',
			parent_id: 'parent-from-describe'
		});

		const emitSpy = vi.spyOn(testSocketio.client, 'emit');

		await vi.waitFor(() => {
			expect(testSocketio.hierarchies['child-1']).toEqual([
				{ child_id: 'child-1', parent_id: 'other-parent', inherit: true }
			]);
			expect(serverMessages).toContainEqual({ event: 'read', data: ['child-1'] });
			expect(emitSpy).toHaveBeenCalledWith('read', 'child-1');
		});
	});

	test('unscoped connection patches held ends of linked, link-updated and unlinked relationships', async () => {
		const handler = await SocketioClientHandler.create<DemoResource>({
			namespace: '/demo-resource'
		});
		try {
			const client = handler.socketioClient;
			client.entities = [
				{ id: 'child-1', name: 'Child' } as DemoResource,
				{ id: 'parent-1', name: 'Parent' } as DemoResource
			];
			client.hierarchies = {
				'child-1': [{ child_id: 'child-1', parent_id: 'parent-1', inherit: false, label: 'kept' }]
			};
			const emitSpy = vi.spyOn(client.client, 'emit').mockImplementation(() => client.client);

			client.handleStatus({
				success: 'link-updated',
				id: 'child-1',
				parent_id: 'parent-1',
				inherit: true,
				label: 'renamed',
				order: 3
			});
			const updated = {
				child_id: 'child-1',
				parent_id: 'parent-1',
				inherit: true,
				label: 'renamed',
				order: 3
			};
			expect(client.hierarchies['child-1']).toEqual([updated]);
			expect(client.hierarchies['parent-1']).toEqual([updated]);

			client.handleStatus({ success: 'unlinked', id: 'child-1', parent_id: 'parent-1' });
			expect(client.hierarchies['child-1']).toEqual([]);
			expect(client.hierarchies['parent-1']).toEqual([]);
			expect(client.entities.map((entity) => entity.id)).toEqual(['child-1', 'parent-1']);

			emitSpy.mockClear();
			client.handleStatus({
				success: 'linked',
				id: 'child-1',
				parent_id: 'other-parent',
				inherit: true,
				label: null
			});
			expect(client.hierarchies['child-1']).toEqual([
				{ child_id: 'child-1', parent_id: 'other-parent', inherit: true, label: null }
			]);
			expect(client.hierarchies['other-parent']).toBeUndefined();

			client.handleStatus({
				success: 'linked',
				id: 'unknown-child',
				parent_id: 'unknown-parent',
				inherit: true,
				label: null
			});
			expect(client.hierarchies['unknown-child']).toBeUndefined();
			expect(emitSpy).not.toHaveBeenCalled();
		} finally {
			handler.disconnect();
		}
	});

	test('removes a descendant from this view when its last ancestor path is unlinked', async () => {
		testSocketio.entities = [{ id: 'child-1', name: 'Child' } as DemoResource];
		testSocketio.hierarchies = {
			'child-1': [{ child_id: 'child-1', parent_id: 'child-1-parent', inherit: true }]
		};

		testSocketio.handleStatus({
			success: 'unlinked',
			id: 'child-1',
			parent_id: 'child-1-parent',
			ancestor_id: parentId
		});

		expect(testSocketio.entities).toEqual([]);
		expect(testSocketio.hierarchies['child-1']).toBeUndefined();
		expect(serverMessages).not.toContainEqual({ event: 'read', data: ['child-1'] });
	});

	test('prunes descendants without an alternate path when an ancestor is rejected', () => {
		testSocketio.entities = [
			{ id: 'child-1', name: 'Child' } as DemoResource,
			{ id: 'grandchild-1', name: 'Grandchild' } as DemoResource
		];
		testSocketio.hierarchies = {
			'grandchild-1': [{ child_id: 'grandchild-1', parent_id: 'child-1', inherit: true }]
		};

		testSocketio.handleDeleted('child-1');

		expect(testSocketio.entities).toEqual([]);
		expect(testSocketio.hierarchies['grandchild-1']).toBeUndefined();
	});

	test.todo('handleStatus for "error" logs the error message', async () => {
		const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

		serverSocket.emit('status', { error: 'other', detail: 'Something went wrong' });

		await vi.waitFor(() => {
			expect(consoleErrorSpy).toHaveBeenCalledWith(
				'🧦🔥 SocketIO error status received:',
				'Something went wrong'
			);
		});

		consoleErrorSpy.mockRestore();
	});
});
