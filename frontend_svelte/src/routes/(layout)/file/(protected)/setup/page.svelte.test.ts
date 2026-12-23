import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';

import type { FileExtended } from '$lib/types';

import Page from './+page.svelte';
import type { PageData } from './$types';

vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/file/setup') } }));
vi.mock('$lib/userInterface', () => ({ initDropdown: vi.fn(), initOverlay: vi.fn() }));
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
		selections: Record<string, string[]> = {};
		getSelectedEntities = () => undefined;
		bulkDelete = bulkDelete;
		client = { on: vi.fn(), disconnect: vi.fn() };

		constructor(_: unknown, { snapshot }: { snapshot: { entities: FileExtended[] } }) {
			this.entities = snapshot.entities;
			if (preselected.length) this.selections.selected = [...preselected];
		}

		addSelection(name: string) {
			this.selections[name] = [];
		}

		removeSelection(name: string) {
			delete this.selections[name];
		}
	}
}));

const { bulkDelete, preselected } = vi.hoisted(() => ({
	bulkDelete: vi.fn(),
	preselected: [] as string[]
}));

afterEach(() => {
	vi.unstubAllGlobals();
	bulkDelete.mockClear();
	preselected.splice(0);
});

const report: FileExtended = {
	id: 'file-1',
	name: 'report.pdf',
	media_type: 'application/pdf',
	size: 512,
	category: null,
	language: null
};

const pageData = (entities: FileExtended[]): PageData => ({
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
			entities,
			cursor: 0
		},
		identities: []
	}
});

test('defaults to the metadata table and switches between the three placeholder views', async () => {
	render(Page, { data: pageData([report]) });

	const table = await screen.findByRole('table');
	expect(screen.getByText('report.pdf')).toBeVisible();
	expect(screen.queryByRole('link', { name: 'report.pdf' })).toBeNull();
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

test('deletes all selected files from the table header menu', async () => {
	preselected.push('file-1', 'file-2');
	render(Page, { data: pageData([report, { ...report, id: 'file-2', name: 'data.zip' }]) });

	await fireEvent.click(await screen.findByRole('button', { name: 'Delete selected' }));

	expect(bulkDelete).toHaveBeenCalledWith(['file-1', 'file-2']);
});

test('previews a stored file from its table row in the shared preview dialog', async () => {
	const fetch = vi.fn(async () => new Response(new Blob(['%PDF'], { type: 'application/pdf' })));
	vi.stubGlobal('fetch', fetch);
	vi.stubGlobal(
		'URL',
		class extends URL {
			static createObjectURL = vi.fn(() => 'blob:report');
			static revokeObjectURL = vi.fn();
		}
	);
	const archive: FileExtended = {
		...report,
		id: 'file-2',
		name: 'data.zip',
		media_type: 'application/zip'
	};
	render(Page, { data: pageData([report, archive]) });
	const dialog = screen.getByRole<HTMLDialogElement>('dialog', { hidden: true });
	dialog.showModal = () => (dialog.open = true);

	expect(await screen.findByRole('button', { name: 'Preview data.zip' })).toBeDisabled();
	await fireEvent.click(screen.getByRole('button', { name: 'Preview report.pdf' }));
	const preview = await screen.findByRole('dialog', { name: 'report.pdf' });
	await vi.waitFor(() =>
		expect(within(preview).getByLabelText('report.pdf')).toHaveAttribute('data', 'blob:report')
	);
	expect(fetch).toHaveBeenCalledWith('/api/files/file-1/content?v=512');
});
