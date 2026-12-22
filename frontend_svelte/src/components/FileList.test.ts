import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';

import FileList from './FileList.svelte';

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
	render(FileList, { files: [audio] });
	const dialog = screen.getByRole<HTMLDialogElement>('dialog', { hidden: true });
	dialog.showModal = () => (dialog.open = true);
	dialog.close = () => {
		dialog.open = false;
		dialog.dispatchEvent(new Event('close'));
	};

	await fireEvent.click(screen.getByRole('button', { name: 'Preview voice.webm' }));
	const preview = screen.getByRole('dialog', { name: 'voice.webm' });
	expect(preview.querySelector('audio')).toHaveAttribute('src', 'blob:voice');
	expect(createObjectURL).toHaveBeenCalledWith(audio);

	await fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:voice');
	expect(dialog.querySelector('audio')).toBeNull();
	expect(screen.getByRole('button', { name: 'Preview voice.webm' })).toBeVisible();
});
