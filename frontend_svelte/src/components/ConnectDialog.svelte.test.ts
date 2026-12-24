import { fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

import { EntityContainer } from '$lib/entityContainer.svelte';
import type { SocketIO } from '$lib/socketio.svelte';
import type { AnyEntityExtended } from '$lib/types';

import ConnectDialog from './ConnectDialog.svelte';

vi.mock('$lib/userInterface', () => ({ initTooltip: vi.fn() }));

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
});
