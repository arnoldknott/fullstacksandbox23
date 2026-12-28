import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';

import { Action, IdentityType } from '$lib/accessHandler';
import { EntityContainer } from '$lib/entityContainer.svelte';
import type { SocketIO } from '$lib/socketio.svelte';
import { StagedFiles } from '$lib/stagedFiles.svelte';
import type { FileExtended } from '$lib/types';

import FileList from './FileList.svelte';

vi.mock('$lib/userInterface', () => ({
	initDropdown: vi.fn(),
	initOverlay: vi.fn(),
	initTooltip: vi.fn()
}));

const renderList = (
	staged: StagedFiles,
	sharedCategory: string | null = null,
	connectable = false
) => {
	const result = render(FileList, { staged, editable: true, sharedCategory, connectable });
	for (const dialog of screen.getAllByRole<HTMLDialogElement>('dialog', { hidden: true })) {
		dialog.showModal = () => (dialog.open = true);
		dialog.close = () => {
			dialog.open = false;
			dialog.dispatchEvent(new Event('close'));
		};
	}
	return result;
};

afterEach(() => vi.unstubAllGlobals());

test('opens the selected file in a preview dialog and releases its preview URL on close', async () => {
	const audio = new File(['recording'], 'voice.webm', { type: 'audio/webm' });
	const createObjectURL = vi.fn(() => 'blob:voice');
	const revokeObjectURL = vi.fn();
	vi.stubGlobal(
		'URL',
		class extends URL {
			static createObjectURL = createObjectURL;
			static revokeObjectURL = revokeObjectURL;
		}
	);
	const staged = new StagedFiles();
	staged.files = [audio];
	renderList(staged);

	await fireEvent.click(screen.getByRole('button', { name: 'Preview voice.webm' }));
	const preview = screen.getByRole('dialog', { name: 'voice.webm' });
	expect(preview.querySelector('audio')).toHaveAttribute('src', 'blob:voice');
	expect(createObjectURL).toHaveBeenCalledWith(audio);

	await fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:voice');
	expect(document.querySelector('audio')).toBeNull();
	expect(screen.getByRole('button', { name: 'Preview voice.webm' })).toBeVisible();
});

test('previews a stored PDF from an in-memory copy because the backend serves it as a download', async () => {
	const pdf = new Blob(['%PDF'], { type: 'application/pdf' });
	const fetch = vi.fn(async () => new Response(pdf));
	vi.stubGlobal('fetch', fetch);
	const createObjectURL = vi.fn(() => 'blob:report');
	const revokeObjectURL = vi.fn();
	vi.stubGlobal(
		'URL',
		class extends URL {
			static createObjectURL = createObjectURL;
			static revokeObjectURL = revokeObjectURL;
		}
	);
	const container = new EntityContainer<FileExtended>();
	container.entities = [
		{
			id: '6f1c1a4e-2b1d-4f5a-9b7c-1d2e3f4a5b6c',
			name: 'report.pdf',
			media_type: 'application/pdf',
			size: 4,
			category: null,
			language: null
		}
	];
	const [file] = container.entities;
	renderList(new StagedFiles(container, file.id));

	expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
	await fireEvent.click(screen.getByRole('button', { name: 'Preview report.pdf' }));
	const preview = await screen.findByRole('dialog', { name: 'report.pdf' });
	await vi.waitFor(() =>
		expect(preview.querySelector('object')).toHaveAttribute('data', 'blob:report')
	);
	expect(fetch).toHaveBeenCalledWith(`/api/files/${file.id}/content?v=4`);

	await fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:report');
});

const actionsFor = (name: string) =>
	within(screen.getByRole('group', { name: `Actions for ${name}` }));

test('renames a staged file, cancels a rename with Escape and shows its upload progress', async () => {
	const staged = new StagedFiles();
	staged.files = [new File(['x'], 'draft.txt', { type: 'text/plain' })];
	renderList(staged);

	await fireEvent.click(actionsFor('draft.txt').getByRole('button', { name: 'Edit' }));
	const nameInput = screen.getByRole('textbox', { name: 'File name of draft.txt' });
	await fireEvent.input(nameInput, { target: { value: 'discarded.txt' } });
	await fireEvent.keyDown(nameInput, { key: 'Escape' });
	expect(staged.items[0].name).toBe('draft.txt');

	await fireEvent.click(actionsFor('draft.txt').getByRole('button', { name: 'Edit' }));
	const renameInput = screen.getByRole('textbox', { name: 'File name of draft.txt' });
	await fireEvent.input(renameInput, { target: { value: 'final.txt' } });
	await fireEvent.keyDown(renameInput, { key: 'Enter' });
	expect(staged.items[0].name).toBe('final.txt');
	expect(screen.queryByRole('textbox', { name: /File name/ })).not.toBeInTheDocument();

	staged.items[0].status = 'uploading';
	staged.items[0].progress = 0.25;
	const progress = await screen.findByRole('progressbar', { name: 'Uploading final.txt' });
	expect(progress).toHaveAttribute('aria-valuenow', '25');
	expect(actionsFor('final.txt').getByRole('button', { name: 'Delete' })).toBeDisabled();
	expect(screen.getByRole('button', { name: /Edit category for final.txt/ })).toBeDisabled();

	staged.items[0].status = 'staged';
	await fireEvent.click(await actionsFor('final.txt').findByRole('button', { name: 'Delete' }));
	expect(staged.items).toHaveLength(0);
});

test('shows the shared category on every file until a file overrides or clears it', async () => {
	const staged = new StagedFiles();
	staged.files = [
		new File(['a'], 'a.txt', { type: 'text/plain' }),
		new File(['b'], 'b.txt', { type: 'text/plain' })
	];
	renderList(staged, 'shared');
	const badge = (name: string) =>
		screen.getByRole('button', { name: new RegExp(`^Edit category for ${name}`) });
	expect(badge('a.txt')).toHaveAccessibleName('Edit category for a.txt: shared');

	await fireEvent.click(badge('b.txt'));
	const input = screen.getByRole('textbox', { name: 'Category for b.txt' });
	expect(input).toHaveValue('shared');
	await fireEvent.input(input, { target: { value: 'own' } });
	await fireEvent.keyDown(input, { key: 'Enter' });
	expect(staged.items.map((item) => item.category)).toEqual([null, 'own']);

	await fireEvent.click(badge('a.txt'));
	const cleared = screen.getByRole('textbox', { name: 'Category for a.txt' });
	await fireEvent.input(cleared, { target: { value: '' } });
	await fireEvent.blur(cleared);
	expect(staged.items[0].category).toBe('');
	expect(badge('a.txt')).toHaveAccessibleName('Edit category for a.txt: Add category');
	expect(screen.queryByRole('button', { name: /shared category|Remove category/ })).toBeNull();
});

test('marks an invalid category as an error and keeps the previous value on Escape', async () => {
	const staged = new StagedFiles();
	staged.files = [new File(['a'], 'a.txt', { type: 'text/plain' })];
	renderList(staged);
	const badge = () => screen.getByRole('button', { name: /^Edit category for a.txt/ });
	expect(badge()).toHaveAccessibleName('Edit category for a.txt: Add category');

	await fireEvent.click(badge());
	const input = screen.getByRole('textbox', { name: 'Category for a.txt' });
	await fireEvent.input(input, { target: { value: 'Not Kebab' } });
	expect(input).toHaveAttribute('aria-invalid', 'true');
	expect(input.closest('label')).toHaveClass('badge-error');
	await fireEvent.keyDown(input, { key: 'Enter' });
	expect(badge()).toHaveClass('badge-error');
	expect(badge()).toHaveAccessibleName('Edit category for a.txt: Not Kebab (invalid)');

	await fireEvent.click(badge());
	const retry = screen.getByRole('textbox', { name: 'Category for a.txt' });
	await fireEvent.input(retry, { target: { value: 'ignored' } });
	await fireEvent.keyDown(retry, { key: 'Escape' });
	expect(staged.items[0].category).toBe('Not Kebab');
});

test('shares a single file with its own pending access that overrides the common access', async () => {
	const entities = new EntityContainer<FileExtended>();
	const staged = new StagedFiles(entities);
	staged.files = [new File(['a'], 'notes.txt', { type: 'text/plain' })];
	const [item] = staged.items;
	const sharedAccess = [{ resource_id: 'new_common', identity_id: 'alice', action: Action.READ }];
	const { container } = render(FileList, {
		staged,
		editable: true,
		identities: [
			{ id: 'alice', name: 'Alice', type: IdentityType.USER },
			{ id: 'bob', name: 'Bob', type: IdentityType.USER }
		],
		sharedAccess
	});
	const actions = screen.getByRole('group', { name: 'Actions for notes.txt' });
	const shareEntry = (name: string) =>
		container.querySelector<HTMLElement>(`[aria-label="${name}"]`)!.closest('li')!;

	expect(within(actions).getByRole('button', { name: 'Share with' })).toHaveClass('rounded-none');
	expect(shareEntry('Alice').querySelector('.icon-\\[tabler--eye\\]')).not.toBeNull();

	await fireEvent.click(within(shareEntry('Bob')).getByRole('button', { name: 'write' }));
	await fireEvent.click(within(shareEntry('Alice')).getByRole('button', { name: 'remove' }));
	expect(entities.accessPolicies[item.id]).toEqual([
		{ resource_id: item.id, identity_id: 'bob', action: Action.WRITE, public: false }
	]);
	await fireEvent.click(within(actions).getByRole('button', { name: 'Use common access' }));
	expect(item.accessPolicies(sharedAccess)).toEqual(sharedAccess);
	expect(entities.accessPolicies).not.toHaveProperty(item.id);
	expect(within(actions).queryByRole('button', { name: 'Use common access' })).toBeNull();
});

test('offers no file share without identities and no connect unless connectable', () => {
	const staged = new StagedFiles();
	staged.files = [new File(['a'], 'notes.txt')];
	renderList(staged);
	expect(screen.queryByRole('button', { name: 'Share with' })).toBeNull();
	expect(screen.queryByRole('button', { name: 'Connect' })).toBeNull();
});

test('connects each of several new files on its own', async () => {
	const staged = new StagedFiles();
	staged.files = [
		new File(['a'], 'a.txt', { type: 'text/plain' }),
		new File(['b'], 'b.txt', { type: 'text/plain' })
	];
	renderList(staged, null, true);

	await fireEvent.click(actionsFor('b.txt').getByRole('button', { name: 'Connect' }));
	const connect = screen.getByRole('dialog', { name: 'Connect b.txt', hidden: true });
	expect(actionsFor('b.txt').getByRole('button', { name: 'Connect' })).toHaveAttribute(
		'data-overlay',
		`#${connect.id}`
	);
	expect(within(connect).getByRole('button', { name: 'Close', hidden: true })).toHaveAttribute(
		'data-overlay',
		`#${connect.id}`
	);
});

test('mounts the connection dialog of a new file only while its modal is open', async () => {
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe() {}
			disconnect() {}
		}
	);
	const container = new EntityContainer<FileExtended>();
	const socketio = Object.assign(container, {
		namespace: '/file'
	}) as unknown as SocketIO<FileExtended>;
	const staged = new StagedFiles(container);
	staged.files = [new File(['a'], 'a.txt'), new File(['b'], 'b.txt')];
	render(FileList, { staged, connectable: true, socketio, related: {} });
	const connect = screen.getByRole('dialog', { hidden: true, name: /^Connect/ });
	expect(within(connect).queryByRole('listitem')).toBeNull();

	await fireEvent.click(actionsFor('b.txt').getByRole('button', { name: 'Connect' }));
	expect(within(connect).getByRole('listitem', { hidden: true })).toHaveAttribute(
		'data-id',
		staged.items[1].id
	);

	await fireEvent(connect, new CustomEvent('close.overlay'));
	expect(within(connect).queryByRole('listitem', { hidden: true })).toBeNull();
});
