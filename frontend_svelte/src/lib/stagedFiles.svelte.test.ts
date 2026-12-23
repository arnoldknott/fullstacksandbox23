import { afterEach, describe, expect, test, vi } from 'vitest';

import type { FileExtended } from '$lib/types';

import { stubXMLHttpRequest } from '../test/mocks/xmlHttpRequest';
import { StagedFiles } from './stagedFiles.svelte';

afterEach(() => vi.unstubAllGlobals());

const stored = (): FileExtended => ({
	id: '6f1c1a4e-2b1d-4f5a-9b7c-1d2e3f4a5b6c',
	name: 'photo.jpg',
	media_type: 'image/jpeg',
	size: 4,
	category: null,
	language: null
});

describe('StagedFiles uploads', () => {
	test('creates a File per local file with progress, falling back to the common category', async () => {
		const requests = stubXMLHttpRequest();
		const staged = new StagedFiles();
		const video = new File(['video'], 'clip.webm', { type: 'video/webm' });
		staged.files = [video];
		const [item] = staged.items;
		item.name = 'My clip';

		const created = staged.create(item, {
			category: 'shared',
			parentId: 'parent-1',
			inherit: true,
			label: 'intro'
		});
		const [request] = requests;
		const query = new URL(request.url, 'http://localhost').searchParams;
		expect(request.method).toBe('POST');
		expect(Object.fromEntries(query)).toEqual({
			name: 'My clip',
			category: 'shared',
			'parent-id': 'parent-1',
			inherit: 'true',
			label: 'intro'
		});
		expect(request.headers['Content-Type']).toBe('video/webm');
		expect(request.body).toBe(video);

		request.progress(2, 5);
		expect(item.status).toBe('uploading');
		expect(item.progress).toBe(0.4);
		request.respond(201, { id: 'file-1', name: 'My clip' });
		expect(await created).toEqual({ id: 'file-1', name: 'My clip' });
		expect(staged.items).toEqual([]);
	});

	test('keeps failed uploads with the backend error so they can be retried', async () => {
		const requests = stubXMLHttpRequest();
		const staged = new StagedFiles();
		staged.files = [new File(['x'], 'notes.txt', { type: 'text/plain' })];
		const [item] = staged.items;
		item.category = 'own-category';

		const created = staged.create(item, { category: 'shared' });
		expect(new URL(requests[0].url, 'http://localhost').searchParams.get('category')).toBe(
			'own-category'
		);
		requests[0].respond(403, { detail: 'File writes require login.' });

		expect(await created).toBeUndefined();
		expect(staged.items).toEqual([item]);
		expect(item.status).toBe('error');
		expect(item.error).toBe('File writes require login.');
	});

	test('an emptied file category overrides the shared category', () => {
		const requests = stubXMLHttpRequest();
		const staged = new StagedFiles();
		staged.files = [new File(['x'], 'notes.txt', { type: 'text/plain' })];
		staged.items[0].category = '';

		void staged.create(staged.items[0], { category: 'shared' });
		expect(new URL(requests[0].url, 'http://localhost').searchParams.has('category')).toBe(false);
	});
});

describe('StagedFiles for a stored File', () => {
	test('replaces the stored content with the latest local file and restores the name on discard', () => {
		const file = stored();
		const staged = new StagedFiles(() => file);
		const [item] = staged.items;
		expect(item.contentUrl).toBe(`/api/files/${file.id}/content?v=4`);

		const picture = new File(['picture'], 'picture.png', { type: 'image/png' });
		const recording = new File(['video'], 'video.webm', { type: 'video/webm' });
		staged.files = [...staged.files, picture];
		staged.files = [...staged.files, recording];
		expect(staged.items).toHaveLength(1);
		expect(item.file).toBe(recording);
		expect(file.name).toBe('video.webm');
		expect(item.contentUrl).toBeUndefined();

		staged.remove(item);
		expect(item.file).toBeUndefined();
		expect(file.name).toBe('photo.jpg');
	});

	test('uploads a replacement to the content endpoint', async () => {
		const requests = stubXMLHttpRequest();
		const file = stored();
		const staged = new StagedFiles(() => file);
		const [item] = staged.items;
		staged.files = [new File(['video'], 'video.webm', { type: 'video/webm' })];

		const replaced = staged.replace(item);
		expect(requests[0].method).toBe('PUT');
		expect(requests[0].url).toBe(`/api/files/${file.id}/content`);
		requests[0].respond(200, { ...file, media_type: 'video/webm', size: 5 });

		expect(await replaced).toMatchObject({ media_type: 'video/webm' });
		expect(item.file).toBeUndefined();
		expect(file.name).toBe('video.webm');
		expect(staged.items).toEqual([item]);
	});
});
