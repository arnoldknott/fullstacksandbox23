import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, test, vi } from 'vitest';

import { Action } from '$lib/accessHandler';
import { EntityContainer } from '$lib/entityContainer.svelte';
import type { SocketIO } from '$lib/socketio.svelte';
import { StagedFiles } from '$lib/stagedFiles.svelte';
import type { FileExtended } from '$lib/types';

import FileForm from './FileForm.svelte';

vi.mock('$lib/userInterface', () => ({
	initDropdown: vi.fn(),
	initOverlay: vi.fn(),
	initTooltip: vi.fn(),
	initTabs: vi.fn()
}));

afterEach(() => vi.unstubAllGlobals());

const renderForm = (single = false) => {
	const container = new EntityContainer<FileExtended>();
	container.entities = [
		{ id: 'file-1', name: '', media_type: '', size: 0, category: null, language: null }
	];
	const [file] = container.entities;
	container.accessRights = { [file.id]: Action.OWN };
	return render(FileForm, {
		file,
		shareOptions: [],
		socketio: container as unknown as SocketIO<FileExtended>,
		staged: single ? new StagedFiles(container, file.id) : new StagedFiles(container)
	});
};

test.each([
	[false, ['Common Category', 'Common Connections', 'Common Access']],
	[true, ['Category', 'Connections', 'Access']]
])('titles the shared sections for several files or one file (single: %s)', (single, titles) => {
	renderForm(single);
	for (const title of titles) expect(screen.getByText(title, { exact: true })).toBeVisible();
	if (single) expect(screen.queryByText(/^Common /)).toBeNull();
});

test('opens the upload drop zone by default and switches to the matching capture controls', async () => {
	renderForm();

	const upload = screen.getByRole('tab', { name: 'Upload', selected: true });
	expect(
		within(screen.getByRole('tabpanel', { name: 'Upload' })).getByRole('button', {
			name: 'Select files or drop them here'
		})
	).toBeVisible();

	await fireEvent.keyDown(upload, { key: 'ArrowRight' });
	expect(screen.getByRole('tab', { name: 'Audio', selected: true })).toHaveFocus();
	expect(screen.getByRole('tabpanel', { name: 'Audio' })).toHaveTextContent(
		'Or open the recorder app / pick an audio file'
	);

	await fireEvent.click(screen.getByRole('tab', { name: 'Picture' }));
	expect(
		within(screen.getByRole('tabpanel', { name: 'Picture' })).getByRole('button', {
			name: 'Open camera'
		})
	).toBeVisible();

	await fireEvent.click(screen.getByRole('tab', { name: 'Video' }));
	expect(screen.getByRole('tabpanel', { name: 'Video' })).toHaveTextContent(
		'Or open the camera app / pick a video'
	);
	expect(screen.queryByRole('tabpanel', { name: 'Picture' })).not.toBeInTheDocument();
});

test('releases the media stream if permission is granted after leaving the capture tab', async () => {
	const stop = vi.fn();
	const streamRequest = Promise.withResolvers<{ getTracks: () => { stop: () => void }[] }>();
	const getUserMedia = vi.fn(() => streamRequest.promise);
	vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
	renderForm();

	await fireEvent.click(screen.getByRole('tab', { name: 'Picture' }));
	await fireEvent.click(screen.getByRole('button', { name: 'Open camera' }));
	expect(getUserMedia).toHaveBeenCalledOnce();
	await fireEvent.click(screen.getByRole('tab', { name: 'Upload' }));

	streamRequest.resolve({ getTracks: () => [{ stop }] });
	await streamRequest.promise;
	expect(stop).toHaveBeenCalledOnce();
});

test('keeps uploads and completed captures in one list across tab switches', async () => {
	const { container } = renderForm();
	const selectFile = async (type: string, file: File) => {
		const input = container.querySelector<HTMLInputElement>(`input[type="file"]${type}`);
		if (!input) throw new Error('Expected the active tab to have a file input');
		await fireEvent.change(input, { target: { files: [file] } });
	};

	await selectFile('', new File(['report'], 'report.txt', { type: 'text/plain' }));
	await fireEvent.click(screen.getByRole('tab', { name: 'Audio' }));
	await selectFile('[accept="audio/*"]', new File(['audio'], 'voice.webm', { type: 'audio/webm' }));
	await fireEvent.click(screen.getByRole('tab', { name: 'Upload' }));
	await selectFile('', new File(['notes'], 'notes.txt', { type: 'text/plain' }));

	const list = within(screen.getByRole('list', { name: 'Selected and captured files' }));
	expect(list.getAllByRole('listitem')).toHaveLength(3);
	expect(list.getByText('report.txt')).toBeVisible();
	expect(list.getByRole('button', { name: 'Preview voice.webm' })).toBeVisible();
	expect(list.getByText('notes.txt')).toBeVisible();

	await fireEvent.click(
		within(list.getByRole('group', { name: 'Actions for voice.webm' })).getByRole('button', {
			name: 'Delete'
		})
	);
	expect(list.queryByText('voice.webm')).not.toBeInTheDocument();
	expect(list.getAllByRole('listitem')).toHaveLength(2);
});

test.each([false, true])(
	'releases video devices and only adds explicitly stopped recordings (%s)',
	async (save) => {
		const stopCamera = vi.fn();
		const stopMicrophone = vi.fn();
		const getUserMedia = vi.fn(async () => ({
			getTracks: () => [{ stop: stopCamera }, { stop: stopMicrophone }]
		}));
		vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
		vi.stubGlobal(
			'MediaRecorder',
			class {
				static isTypeSupported = () => true;
				state = 'recording';
				mimeType = 'video/webm';
				start = vi.fn();
				ondataavailable?: (event: { data: Blob }) => void;
				onstop?: () => void;
				stop() {
					this.state = 'inactive';
					this.ondataavailable?.({ data: new Blob(['video'], { type: this.mimeType }) });
					this.onstop?.();
				}
			}
		);
		renderForm();

		await fireEvent.click(screen.getByRole('tab', { name: 'Video' }));
		await fireEvent.click(screen.getByRole('button', { name: 'Start recording' }));
		const stop = await screen.findByRole('button', { name: 'Stop recording' });
		if (save) await fireEvent.click(stop);
		await fireEvent.click(screen.getByRole('tab', { name: 'Upload' }));

		expect(stopCamera).toHaveBeenCalledOnce();
		expect(stopMicrophone).toHaveBeenCalledOnce();
		const previewButton = screen.queryByRole('button', { name: /^Preview video-.*\.webm$/ });
		if (save) expect(previewButton).toBeVisible();
		else expect(previewButton).not.toBeInTheDocument();
	}
);
