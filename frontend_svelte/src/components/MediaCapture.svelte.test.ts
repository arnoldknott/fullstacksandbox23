import { fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import MediaCapture from './MediaCapture.svelte';

const pickAudio = async (file: File) => {
	const input = screen
		.getByText('Or open the recorder app / pick an audio file')
		.querySelector('input') as HTMLInputElement;
	Object.defineProperty(input, 'files', { value: [file], configurable: true });
	await fireEvent.change(input);
};

const revokeObjectURL = vi.fn();
beforeEach(() => {
	vi.stubGlobal(
		'URL',
		class extends URL {
			static createObjectURL = vi.fn(() => 'blob:result');
			static revokeObjectURL = revokeObjectURL;
		}
	);
});
afterEach(() => {
	vi.unstubAllGlobals();
	revokeObjectURL.mockClear();
});

test('adds a finished capture to files immediately without preview', async () => {
	const props = $state({ mediaType: 'audio' as const, files: [] as File[] });
	const { container } = render(MediaCapture, props);
	const file = new File(['voice'], 'voice.webm', { type: 'audio/webm' });

	await pickAudio(file);
	expect(props.files).toEqual([file]);
	expect(container.querySelector('audio')).toBeNull();
});

test('with preview, shows the result and adds it only on Send', async () => {
	const props = $state({ mediaType: 'audio' as const, files: [] as File[], preview: true });
	const { container } = render(MediaCapture, props);
	const discarded = new File(['first'], 'first.webm', { type: 'audio/webm' });
	const sent = new File(['second'], 'second.webm', { type: 'audio/webm' });

	await pickAudio(discarded);
	expect(container.querySelector('audio')).toHaveAttribute('src', 'blob:result');
	expect(props.files).toEqual([]);
	await fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
	expect(revokeObjectURL).toHaveBeenCalledWith('blob:result');
	expect(props.files).toEqual([]);

	await pickAudio(sent);
	await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
	expect(props.files).toEqual([sent]);
	expect(container.querySelector('audio')).toBeNull();
});
