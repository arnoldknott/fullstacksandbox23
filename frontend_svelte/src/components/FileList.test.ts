import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';

import { StagedFiles } from '$lib/stagedFiles.svelte';
import type { FileExtended } from '$lib/types';

import FileList from './FileList.svelte';

const renderList = (staged: StagedFiles, sharedCategory: string | null = null) => {
	const result = render(FileList, { staged, editable: true, sharedCategory });
	const dialog = screen.getByRole<HTMLDialogElement>('dialog', { hidden: true });
	dialog.showModal = () => (dialog.open = true);
	dialog.close = () => {
		dialog.open = false;
		dialog.dispatchEvent(new Event('close'));
	};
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
	const dialog = screen.getByRole<HTMLDialogElement>('dialog', { hidden: true });

	await fireEvent.click(screen.getByRole('button', { name: 'Preview voice.webm' }));
	const preview = screen.getByRole('dialog', { name: 'voice.webm' });
	expect(preview.querySelector('audio')).toHaveAttribute('src', 'blob:voice');
	expect(createObjectURL).toHaveBeenCalledWith(audio);

	await fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:voice');
	expect(dialog.querySelector('audio')).toBeNull();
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
	const file: FileExtended = {
		id: '6f1c1a4e-2b1d-4f5a-9b7c-1d2e3f4a5b6c',
		name: 'report.pdf',
		media_type: 'application/pdf',
		size: 4,
		category: null,
		language: null
	};
	renderList(new StagedFiles(() => file));

	expect(screen.queryByRole('button', { name: 'Remove report.pdf' })).not.toBeInTheDocument();
	await fireEvent.click(screen.getByRole('button', { name: 'Preview report.pdf' }));
	const preview = await screen.findByRole('dialog', { name: 'report.pdf' });
	await vi.waitFor(() =>
		expect(preview.querySelector('object')).toHaveAttribute('data', 'blob:report')
	);
	expect(fetch).toHaveBeenCalledWith(`/api/files/${file.id}/content?v=4`);

	await fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:report');
});

test('renames a staged file and shows its upload progress', async () => {
	const staged = new StagedFiles();
	staged.files = [new File(['x'], 'draft.txt', { type: 'text/plain' })];
	renderList(staged);

	await fireEvent.click(screen.getByRole('button', { name: 'Rename draft.txt' }));
	await fireEvent.input(screen.getByLabelText('File name'), { target: { value: 'final.txt' } });
	await fireEvent.click(screen.getByRole('button', { name: 'Done renaming final.txt' }));
	expect(staged.items[0].name).toBe('final.txt');

	staged.items[0].status = 'uploading';
	staged.items[0].progress = 0.25;
	const progress = await screen.findByRole('progressbar', { name: 'Uploading final.txt' });
	expect(progress).toHaveAttribute('aria-valuenow', '25');
	expect(screen.getByRole('button', { name: 'Remove final.txt' })).toBeDisabled();
});

test('prefills file categories with the shared category until a file overrides it', async () => {
	const staged = new StagedFiles();
	staged.files = [
		new File(['a'], 'a.txt', { type: 'text/plain' }),
		new File(['b'], 'b.txt', { type: 'text/plain' })
	];
	renderList(staged, 'shared');
	const [first, second] = screen.getAllByLabelText('Category for this file (optional)');
	expect(first).toHaveValue('shared');

	await fireEvent.input(second, { target: { value: 'own' } });
	expect(staged.items.map((item) => item.category)).toEqual([null, 'own']);
});
