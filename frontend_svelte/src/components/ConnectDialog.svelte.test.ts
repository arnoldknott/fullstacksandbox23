import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

import { EntityContainer } from '$lib/entityContainer.svelte';
import type { SocketIO } from '$lib/socketio.svelte';
import type { AnyEntityExtended } from '$lib/types';

import ConnectDialog from './ConnectDialog.svelte';

vi.mock('$lib/userInterface', () => ({ initTooltip: vi.fn() }));

// Own connections opened by the dialog (`related: { type: true }`):
const ownConnections = vi.hoisted(
	() => [] as { namespace: string; emit: (event: string) => void; connect: () => void }[]
);
vi.mock('$lib/socketio.svelte', async () => {
	const { EntityContainer } = await import('$lib/entityContainer.svelte');
	return {
		SocketIO: class extends EntityContainer {
			namespace: string;
			client: {
				on: (event: string, handler: () => void) => void;
				emit: () => void;
				disconnect: () => void;
			};
			constructor({ namespace }: { namespace: string }) {
				super();
				this.namespace = namespace;
				const handlers: Record<string, () => void> = {};
				const own = { namespace, emit: vi.fn(), connect: () => handlers.connect?.() };
				this.client = {
					on: (event, handler) => (handlers[event] = handler),
					emit: own.emit,
					disconnect: vi.fn()
				};
				ownConnections.push(own);
			}
		}
	};
});

// Offline stand-in for a connection: the dialog reads entities and hierarchies only.
const connection = (namespace: string, entities: Record<string, unknown>[] = []) => {
	const container = new EntityContainer();
	container.entities = entities as unknown as AnyEntityExtended[];
	return Object.assign(container, { namespace }) as unknown as SocketIO;
};

const parentIds = () =>
	screen
		.getAllByRole('listitem')
		.map((tile) => tile.dataset.id)
		.filter((id) => id?.startsWith('p-'));

describe('ConnectDialog', () => {
	beforeEach(() => {
		vi.stubGlobal(
			'ResizeObserver',
			class {
				observe() {}
				disconnect() {}
			}
		);
	});
	afterEach(() => vi.unstubAllGlobals());

	test('stores the connections of a pending entity as pending hierarchies', async () => {
		const socketio = connection('/text');
		const draft = socketio.createPending({ content: 'Draft' } as never);
		const presentations = connection('/presentation', [{ id: 'p-1', path: '/kick-off' }]);
		const numbers = connection('/number', [{ id: 'n-1', value: 42 }]);
		render(ConnectDialog, {
			socketio,
			resourceId: draft.id,
			related: { presentation: presentations, number: numbers }
		});
		expect(screen.getByText('Draft')).toBeInTheDocument();

		await fireEvent.click(screen.getByRole('button', { name: 'Connect /kick-off as parent' }));
		await fireEvent.click(screen.getByRole('button', { name: 'Connect 42 as child' }));
		expect(socketio.hierarchies[draft.id]).toEqual([
			{ parent_id: 'p-1', child_id: draft.id, inherit: false },
			{ parent_id: draft.id, child_id: 'n-1', inherit: false, order: 1 }
		]);

		await fireEvent.click(screen.getByRole('button', { name: 'Disconnect /kick-off as parent' }));
		expect(socketio.hierarchies[draft.id]).toEqual([
			{ parent_id: draft.id, child_id: 'n-1', inherit: false, order: 1 }
		]);
	});

	test('persists a re-ordered child through move', async () => {
		const socketio = connection('/text', [{ id: 't-1', content: 'Current' }]);
		const numbers = connection('/number', [
			{ id: 'n-1', value: 1 },
			{ id: 'n-2', value: 2 },
			{ id: 'n-3', value: 3 }
		]);
		const move = vi.fn();
		Object.assign(numbers, { move });
		socketio.hierarchies['t-1'] = ['n-1', 'n-2', 'n-3'].map((child_id, index) => ({
			parent_id: 't-1',
			child_id,
			order: index + 1
		}));
		render(ConnectDialog, { socketio, resourceId: 't-1', related: { number: numbers } });

		await fireEvent.keyDown(screen.getByRole('button', { name: /^Re-order 1,/ }), {
			key: 'ArrowRight'
		});
		expect(move).toHaveBeenLastCalledWith('n-1', 'before', 't-1', 'n-3');
		await fireEvent.keyDown(screen.getByRole('button', { name: /^Re-order 1,/ }), {
			key: 'ArrowRight'
		});
		expect(move).toHaveBeenLastCalledWith('n-1', 'after', 't-1', 'n-3');
		await fireEvent.keyDown(screen.getByRole('button', { name: /^Re-order 3,/ }), {
			key: 'ArrowLeft'
		});
		expect(move).toHaveBeenLastCalledWith('n-3', 'before', 't-1', 'n-2');
	});

	test('keeps hidden children in place relative to the shown ones when re-ordering', async () => {
		const socketio = connection('/text', [
			{ id: 't-1', content: 'Current' },
			{ id: 't-2', content: 'Hidden' }
		]);
		const numbers = connection('/number', [
			{ id: 'n-1', value: 1 },
			{ id: 'n-2', value: 2 }
		]);
		const move = vi.fn();
		Object.assign(numbers, { move });
		socketio.hierarchies['t-1'] = ['n-1', 't-2', 'n-2'].map((child_id, index) => ({
			parent_id: 't-1',
			child_id,
			order: index + 1
		}));
		render(ConnectDialog, {
			socketio,
			resourceId: 't-1',
			related: { number: numbers }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Show text children' }));

		await fireEvent.keyDown(screen.getByRole('button', { name: /^Re-order 2,/ }), {
			key: 'ArrowLeft'
		});
		expect(move).toHaveBeenLastCalledWith('n-2', 'before', 't-1', 'n-1');
		const orderOf = (id: string) =>
			socketio.hierarchies['t-1']?.find((link) => link.child_id === id)?.order;
		// Same full order as the backend's `move`: [n-2, n-1, t-2]
		expect(['n-2', 'n-1', 't-2'].map(orderOf)).toEqual([1, 2, 3]);
	});

	test('shows the siblings of a pending entity under its pending parent, without re-ordering', async () => {
		const socketio = connection('/text', [{ id: 't-1', content: 'Sibling' }]);
		const draft = socketio.createPending({ content: 'Draft' } as never);
		const presentations = connection('/presentation', [{ id: 'p-1', path: '/kick-off' }]);
		presentations.hierarchies['p-1'] = [{ parent_id: 'p-1', child_id: 't-1', order: 1 }];
		render(ConnectDialog, {
			socketio,
			resourceId: draft.id,
			related: { presentation: presentations }
		});

		await fireEvent.click(screen.getByRole('button', { name: 'Connect /kick-off as parent' }));
		const siblings = within(screen.getByRole('list', { name: 'Siblings' }));
		expect(siblings.getAllByRole('listitem').map((tile) => tile.dataset.id)).toEqual([
			't-1',
			draft.id
		]);
		expect(screen.queryByRole('button', { name: /^Re-order / })).toBeNull();
	});

	test('sorts connected parents by creation date, parents without dates last', () => {
		const socketio = connection('/text', [{ id: 't-1', content: 'Current' }]);
		const presentations = connection('/presentation', [
			{ id: 'p-undated', path: '/undated' },
			{ id: 'p-new', path: '/new', creation_date: '2024-05-01T00:00:00Z' },
			{ id: 'p-old', path: '/old', creation_date: '2020-05-01T00:00:00Z' }
		]);
		socketio.hierarchies['t-1'] = ['p-undated', 'p-new', 'p-old'].map((parent_id) => ({
			parent_id,
			child_id: 't-1'
		}));
		render(ConnectDialog, {
			socketio,
			resourceId: 't-1',
			related: { presentation: presentations }
		});
		expect(parentIds()).toEqual(['p-old', 'p-new', 'p-undated']);
	});

	test('requests the collection of its own connections on every connect', () => {
		ownConnections.length = 0;
		const socketio = connection('/presentation', [{ id: 'p-1', path: '/kick-off' }]);
		render(ConnectDialog, { socketio, resourceId: 'p-1', related: { text: true } });
		const [text] = ownConnections;
		expect(text.namespace).toBe('/text');
		expect(text.emit).not.toHaveBeenCalled();

		text.connect();
		text.connect();
		expect(text.emit).toHaveBeenNthCalledWith(1, 'read');
		expect(text.emit).toHaveBeenNthCalledWith(2, 'read');
	});
});
