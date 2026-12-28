import { fireEvent, render, screen } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { afterEach, describe, expect, test, vi } from 'vitest';

import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { Action } from '$lib/accessHandler';
import { EntityType } from '$lib/entities';
import { EntityContainer } from '$lib/entityContainer.svelte';
import { SocketIO } from '$lib/socketio.svelte';
import type { StagedFiles } from '$lib/stagedFiles.svelte';
import type { AccessShareOption, AnyEntityExtended, FileExtended, TextExtended } from '$lib/types';

import { stubXMLHttpRequest } from '../test/mocks/xmlHttpRequest';
import AddEntityCard from './AddEntityCard.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('svelte/transition', () => ({ slide: () => ({ duration: 0 }) }));
vi.mock('$lib/userInterface', () => ({ initTabs: vi.fn() }));
vi.mock('$lib/socketio.svelte', async () => {
	const { EntityContainer } = await import('$lib/entityContainer.svelte');
	return {
		SocketIO: class extends EntityContainer {
			submitEntity = vi.fn();
			submitBulk = vi.fn();
			createPending = vi.fn();
			deleteEntity = vi.fn();
			shareEntity = vi.fn();
			link = vi.fn();
			constructor() {
				super();
				this.pendingEntities = [{ id: 'new_text', content: 'Text', category: '' }];
			}
		}
	};
});

// Staged files create real pending entities beside the common draft:
const fileSocketio = () => {
	const socketio = new SocketIO<FileExtended>({});
	vi.mocked(socketio.createPending).mockImplementation((overrides) =>
		EntityContainer.prototype.createPending.call(socketio, overrides)
	);
	return socketio;
};

let staged: StagedFiles | undefined;
const form = createRawSnippet<[AnyEntityExtended, AccessShareOption[], StagedFiles | undefined]>(
	(_entity, _shareOptions, getStaged) => {
		staged = getStaged();
		return { render: () => '<p>Text form</p>' };
	}
);

describe('AddEntityCard delete action', () => {
	test('redirects to the File setup page after requesting deletion', async () => {
		const socketio = new SocketIO<FileExtended>({});
		const file = socketio.pendingEntities[0] as FileExtended;
		socketio.entities.push(file);
		socketio.accessRights[file.id] = Action.OWN;
		render(AddEntityCard, { socketio, entityType: EntityType.FILE, entityId: file.id, form });

		await fireEvent.click(screen.getByRole('button', { name: 'Delete' }));

		expect(socketio.deleteEntity).toHaveBeenCalledWith(file.id);
		expect(goto).toHaveBeenCalledWith(resolve('/(layout)/file/(protected)/setup'));
	});

	test.each([Action.OWN, Action.WRITE, undefined])(
		'only shows Delete with Own access (current right: %s)',
		async (accessRight) => {
			const entity = { id: 'text-1', content: 'Text' };
			const socketio = new SocketIO<TextExtended>({});
			socketio.entities.push(entity);
			if (accessRight) socketio.accessRights[entity.id] = accessRight;
			render(AddEntityCard, { socketio, entityType: EntityType.TEXT, entityId: entity.id, form });

			const button = screen.queryByRole('button', { name: 'Delete' });
			if (accessRight === Action.OWN) {
				expect(button).toBeVisible();
				await fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
				expect(socketio.deleteEntity).toHaveBeenCalledWith(entity.id);
			} else {
				expect(button).not.toBeInTheDocument();
			}
			expect(screen.getByRole('button', { name: 'Save text' })).toBeVisible();
		}
	);
});

describe('AddEntityCard File uploads', () => {
	afterEach(() => vi.unstubAllGlobals());

	test('requires content and a file name before uploading', async () => {
		const requests = stubXMLHttpRequest();
		const socketio = fileSocketio();
		render(AddEntityCard, { socketio, entityType: EntityType.FILE, form });

		await fireEvent.click(screen.getByRole('button', { name: 'Save file' }));
		expect(screen.getByRole('alert')).toHaveTextContent('Add at least one file.');

		staged!.files = [new File(['x'], 'notes.txt')];
		staged!.items[0].name = '  ';
		await fireEvent.click(screen.getByRole('button', { name: 'Save file' }));
		expect(screen.getByRole('alert')).toHaveTextContent('File name is required.');
		expect(requests).toHaveLength(0);
		expect(socketio.submitEntity).not.toHaveBeenCalled();
	});

	test('uploads each staged file over REST together with its shares and links and resets the draft', async () => {
		const requests = stubXMLHttpRequest();
		const socketio = fileSocketio();
		const draft = socketio.pendingEntities[0] as FileExtended;
		draft.category = 'shared';
		const commonAccess = [{ resource_id: draft.id, identity_id: 'team-1', action: Action.READ }];
		socketio.accessPolicies[draft.id] = commonAccess;
		render(AddEntityCard, { socketio, entityType: EntityType.FILE, form });
		staged!.files = [new File(['a'], 'a.txt'), new File(['b'], 'b.txt')];
		const [first, second] = staged!.items;
		expect(socketio.pendingEntities.map(({ id }) => id)).toEqual([second.id, first.id, draft.id]);
		// b.txt gets pending access of its own instead of the common access:
		second.share(commonAccess, { identity_id: 'team-1' });
		second.share(commonAccess, { identity_id: 'user-2', public: false }, Action.WRITE);
		// Every file gets the common connections, b.txt one more of its own:
		socketio.addPendingHierarchy(draft.id, { parent_id: 'text-1', inherit: true, label: 'cover' });
		socketio.addPendingHierarchy(second.id, { parent_id: 'presentation-1' });

		await fireEvent.click(screen.getByRole('button', { name: 'Save file' }));
		expect(screen.getByRole('button', { name: 'Save file' })).toBeDisabled();
		const queries = requests.map(({ url }) => new URL(url, 'http://localhost').searchParams);
		expect(
			queries.map((query) => [query.get('name'), query.get('category'), query.get('submitted-id')])
		).toEqual([
			['a.txt', 'shared', first.id],
			['b.txt', 'shared', second.id]
		]);
		// Each file's `new_` id marks the File in its access policies and links:
		expect(queries.map((query) => JSON.parse(query.get('access-policies')!))).toEqual([
			[{ resource_id: first.id, identity_id: 'team-1', action: Action.READ }],
			[{ resource_id: second.id, identity_id: 'user-2', action: Action.WRITE, public: false }]
		]);
		const cover = { parent_id: 'text-1', inherit: true, label: 'cover' };
		expect(queries.map((query) => JSON.parse(query.get('hierarchies')!))).toEqual([
			[{ ...cover, child_id: first.id }],
			[
				{ ...cover, child_id: second.id },
				{ parent_id: 'presentation-1', child_id: second.id }
			]
		]);
		requests[0].respond(201, { id: 'file-a' });
		requests[1].respond(201, { id: 'file-b' });

		await vi.waitFor(() => expect(socketio.createPending).toHaveBeenLastCalledWith());
		expect(socketio.submitEntity).not.toHaveBeenCalled();
		expect(socketio.shareEntity).not.toHaveBeenCalled();
		expect(socketio.link).not.toHaveBeenCalled();
		expect(socketio.deleteEntity).toHaveBeenCalledWith(draft.id);
		expect(staged!.items).toEqual([]);
		expect(socketio.accessPolicies).not.toHaveProperty(second.id);
		expect(socketio.hierarchies).toEqual({});
	});

	test('keeps the draft open when an upload fails', async () => {
		const requests = stubXMLHttpRequest();
		const socketio = fileSocketio();
		render(AddEntityCard, { socketio, entityType: EntityType.FILE, form });
		staged!.files = [new File(['a'], 'a.txt')];
		const stagingCalls = vi.mocked(socketio.createPending).mock.calls.length;

		await fireEvent.click(screen.getByRole('button', { name: 'Save file' }));
		requests[0].respond(500, 'Server error');

		expect(await screen.findByRole('alert')).toHaveTextContent('Some files could not be uploaded');
		expect(socketio.createPending).toHaveBeenCalledTimes(stagingCalls);
		expect(staged!.items[0].status).toBe('error');
	});

	test('saves metadata over Socket.IO and replaces the stored content', async () => {
		const requests = stubXMLHttpRequest();
		const socketio = fileSocketio();
		socketio.entities.push({
			id: '6f1c1a4e-2b1d-4f5a-9b7c-1d2e3f4a5b6c',
			name: 'photo.jpg',
			media_type: 'image/jpeg',
			size: 1,
			category: null,
			language: null
		});
		const [file] = socketio.entities;
		render(AddEntityCard, { socketio, entityType: EntityType.FILE, entityId: file.id, form });
		staged!.files = [new File(['video'], 'video.webm', { type: 'video/webm' })];

		await fireEvent.click(screen.getByRole('button', { name: 'Save file' }));
		expect(socketio.submitEntity).toHaveBeenCalledWith(file);
		expect(file.name).toBe('video.webm');
		expect(requests[0].method).toBe('PUT');
		expect(requests[0].url).toBe(`/api/files/${file.id}/content`);
		requests[0].respond(200, { ...file, media_type: 'video/webm' });
		await vi.waitFor(() => expect(staged!.items[0].file).toBeUndefined());
	});
});

describe('AddEntityCard validation', () => {
	test('blocks invalid category saves without clearing the pending entity and allows correction', async () => {
		const socketio = new SocketIO<TextExtended>({});
		socketio.pendingEntities[0].category = 'Bad';
		render(AddEntityCard, { socketio, entityType: EntityType.TEXT, form });
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(screen.getByRole('alert')).toHaveTextContent('Category must contain only');
		expect(socketio.submitBulk).not.toHaveBeenCalled();
		expect(socketio.createPending).not.toHaveBeenCalled();

		socketio.pendingEntities[0].category = '';
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(socketio.pendingEntities[0].category).toBeNull();
		expect(socketio.submitBulk).toHaveBeenCalledWith(undefined, false);
	});

	test.each([EntityType.TEXT, EntityType.NUMBER])(
		'does not request inheritance when creating a standalone %s',
		async (entityType) => {
			const socketio = new SocketIO<TextExtended>({});
			render(AddEntityCard, { socketio, entityType, inheritPending: true, form });
			await fireEvent.click(screen.getByRole('button', { name: `Save ${entityType}` }));
			expect(socketio.submitBulk).toHaveBeenCalledWith(undefined, false);
		}
	);

	test('preserves inheritance when creating an unlabeled child', async () => {
		const socketio = new SocketIO<TextExtended>({});
		render(AddEntityCard, {
			socketio,
			entityType: EntityType.TEXT,
			parentId: 'parent-1',
			inheritPending: true,
			form
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(socketio.submitBulk).toHaveBeenCalledWith('parent-1', true);
	});

	test('submits a valid label for its parent without adding it to the resource', async () => {
		const socketio = new SocketIO<TextExtended>({});
		const entity = socketio.pendingEntities[0];
		render(AddEntityCard, {
			socketio,
			entityType: EntityType.TEXT,
			parentId: 'parent-1',
			labelPending: 'heading',
			inheritPending: true,
			form
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(socketio.submitEntity).toHaveBeenCalledWith(entity, 'parent-1', true, 'heading');
		expect(socketio.submitBulk).not.toHaveBeenCalled();
		expect(entity).not.toHaveProperty('label');
	});

	test('rejects an invalid label but permits an unlabeled relationship', async () => {
		const socketio = new SocketIO<TextExtended>({});
		const { rerender } = render(AddEntityCard, {
			socketio,
			entityType: EntityType.TEXT,
			parentId: 'parent-1',
			labelPending: 'Not a label',
			form
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(screen.getByRole('alert')).toHaveTextContent('Label must contain only');
		expect(socketio.submitEntity).not.toHaveBeenCalled();
		expect(socketio.submitBulk).not.toHaveBeenCalled();

		await rerender({ labelPending: '' });
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(socketio.submitBulk).toHaveBeenCalledWith('parent-1', false);
	});

	test('does not submit multiple resources with the same parent-specific label', async () => {
		const socketio = new SocketIO<TextExtended>({});
		socketio.pendingEntities.push({ id: 'new_second', content: 'Second' });
		render(AddEntityCard, {
			socketio,
			entityType: EntityType.TEXT,
			parentId: 'parent-1',
			labelPending: 'heading',
			form
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Save text' }));
		expect(screen.getByRole('alert')).toHaveTextContent('Create one resource at a time');
		expect(socketio.submitEntity).not.toHaveBeenCalled();
		expect(socketio.submitBulk).not.toHaveBeenCalled();
	});
});
