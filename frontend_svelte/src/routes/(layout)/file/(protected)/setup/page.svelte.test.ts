import { fireEvent, render, screen } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';

import type { FileExtended } from '$lib/types';

import Page from './+page.svelte';
import type { PageData } from './$types';

vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/file/setup') } }));
vi.mock('svelte/animate', () => ({ flip: () => ({ duration: 0 }) }));
vi.mock('svelte/transition', () => ({
	fade: () => ({ duration: 0 }),
	slide: () => ({ duration: 0 })
}));
vi.mock('$lib/socketio.svelte', () => ({
	SocketIO: class {
		entities: FileExtended[];
		pendingEntities = [];
		accessRights = {};
		selections = {};
		getSelectedEntities = () => undefined;
		client = { on: vi.fn(), disconnect: vi.fn() };

		constructor(_: unknown, { snapshot }: { snapshot: { entities: FileExtended[] } }) {
			this.entities = snapshot.entities;
		}
	}
}));

test('defaults to the metadata table and switches between the three placeholder views', async () => {
	const data: PageData = {
		backendAPIConfiguration: {
			backendFqdn: 'localhost',
			restApiPath: '/api/v1',
			websocketPath: '/ws/v1',
			socketIOPath: '/socketio/v1'
		},
		showWelcome: false,
		session: {
			loggedIn: true,
			sessionId: 'session-1',
			status: undefined,
			sessionOwnerProvider: undefined,
			microsoftProfile: undefined,
			linkedinProfile: undefined,
			currentUser: undefined
		},
		payload: {
			snapshot: {
				entities: [
					{
						id: 'file-1',
						name: 'report.pdf',
						media_type: 'application/pdf',
						size: 512,
						category: null,
						language: null
					}
				],
				cursor: 0
			},
			identities: []
		}
	};
	render(Page, { data });

	const table = await screen.findByRole('table');
	expect(screen.getByRole('link', { name: 'report.pdf' })).toBeVisible();
	const tableButton = screen.getByRole('button', { name: 'Table', pressed: true });

	for (const [view, message] of [
		['Preview', 'Preview mode is not developed yet'],
		['Grid', 'Grid view mode is not developed yet'],
		['List', 'List view mode is not developed yet']
	]) {
		await fireEvent.click(screen.getByRole('button', { name: view, pressed: false }));
		expect(screen.getByRole('button', { name: view, pressed: true })).toBeVisible();
		expect(screen.getByText(message).closest('.hidden')).toBeNull();
		expect(table.closest('.hidden')).not.toBeNull();
	}

	await fireEvent.click(tableButton);
	expect(table.closest('.hidden')).toBeNull();
});
