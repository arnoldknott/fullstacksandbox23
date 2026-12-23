import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, test, vi } from 'vitest';

import { goto } from '$app/navigation';
import { Action } from '$lib/accessHandler';
import type { SocketIO } from '$lib/socketio.svelte';

import ActionButtons from './ActionButtons.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/paths', () => ({
	resolve: (path: string, params: Record<string, string>) => path.replace('[id]', params.id)
}));
vi.mock('$lib/userInterface', () => ({
	initDropdown: vi.fn(),
	initOverlay: vi.fn(),
	initTooltip: vi.fn()
}));

const renderButtons = (accessRight: Action | undefined) => {
	const socketio = {
		identities: [],
		accessPolicies: {},
		deleteEntity: vi.fn()
	} as unknown as SocketIO;
	render(ActionButtons, { resourceId: 'file-1', accessRight, socketio, entityType: 'file' });
	return socketio;
};

const buttonNames = () =>
	screen
		.queryAllByRole('button')
		.filter((button) => !button.closest('[role="dialog"]'))
		.map((button) => button.getAttribute('aria-label'));

describe('ActionButtons', () => {
	test.each([
		[Action.OWN, ['Edit', 'Connect', 'Share with', 'Delete']],
		[Action.WRITE, ['Edit', 'Connect']],
		[Action.CONNECT, ['Connect']],
		[Action.READ, []]
	])('shows the actions allowed by %s access', (accessRight, expected) => {
		renderButtons(accessRight);
		expect(buttonNames()).toEqual(expected);
	});

	test('rounds only the outer buttons of the row', () => {
		renderButtons(Action.WRITE);
		expect(screen.getByRole('button', { name: 'Edit' })).toHaveClass('rounded-l-full');
		expect(screen.getByRole('button', { name: 'Connect' })).toHaveClass('rounded-r-full');
		expect(screen.getByRole('button', { name: 'Edit' })).not.toHaveClass('btn-circle');
	});

	test('draws a lone action as a circle', () => {
		renderButtons(Action.CONNECT);
		expect(screen.getByRole('button', { name: 'Connect' })).toHaveClass(
			'rounded-full',
			'btn-circle'
		);
	});

	test('edit opens the setup page and delete removes the entity', async () => {
		const socketio = renderButtons(Action.OWN);
		await fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
		expect(goto).toHaveBeenCalledWith('/(layout)/file/(protected)/setup/file-1');
		await fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
		expect(socketio.deleteEntity).toHaveBeenCalledWith('file-1');
	});

	test('mounts the connect dialog only while its modal is open', async () => {
		vi.stubGlobal(
			'ResizeObserver',
			class {
				observe() {}
				disconnect() {}
			}
		);
		const socketio = {
			namespace: '/file',
			identities: [],
			accessPolicies: {},
			accessRights: {},
			entities: [{ id: 'file-1', name: 'notes.txt' }],
			hierarchies: {}
		} as unknown as SocketIO;
		render(ActionButtons, {
			resourceId: 'file-1',
			accessRight: Action.CONNECT,
			socketio,
			entityType: 'file',
			related: {}
		});
		const modal = screen.getByRole('dialog', { hidden: true });
		expect(screen.queryByText('notes.txt')).toBeNull();

		await fireEvent(modal, new CustomEvent('open.overlay'));
		expect(screen.getByText('notes.txt')).toBeInTheDocument();

		await fireEvent(modal, new CustomEvent('close.overlay'));
		expect(screen.queryByText('notes.txt')).toBeNull();
		vi.unstubAllGlobals();
	});
});
