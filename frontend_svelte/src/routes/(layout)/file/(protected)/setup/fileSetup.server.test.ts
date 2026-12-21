import { beforeEach, describe, expect, test, vi } from 'vitest';

import { Action } from '$lib/accessHandler';
import type { FileExtended } from '$lib/types';

import { load as loadDetail } from './[id]/+page.server';
import { load as loadList } from './+page.server';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	getEntity: vi.fn(),
	getSnapshot: vi.fn(),
	getAccessPolicies: vi.fn(),
	getAllIdentities: vi.fn().mockResolvedValue([])
}));

vi.mock('$lib/server/apis/backendApi', () => ({ backendAPI: mocks }));
vi.mock('$lib/server/apis/msgraph', () => ({
	microsoftGraph: { getAttachedTeamsAsIdentities: vi.fn().mockResolvedValue([]) }
}));

const metadata: FileExtended = {
	id: 'c6991122-f9b5-4821-af84-40341ebdeb3f',
	name: 'report.pdf',
	media_type: 'application/pdf',
	size: 512,
	category: null,
	language: 'en'
};
const policy = { resource_id: metadata.id, action: Action.READ, public: true };
const locals = { sessionData: { sessionId: 'session-1' } };

describe('file setup loads', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		mocks.getSnapshot.mockResolvedValue({ entities: [{ ...metadata }], cursor: 4 });
		mocks.getEntity.mockResolvedValue({ entity: { ...metadata }, cursor: 7 });
		mocks.getAccessPolicies.mockResolvedValue([policy]);
	});

	test('loads the metadata snapshot with policies for the matching file', async () => {
		mocks.get.mockResolvedValue(Response.json([policy, { ...policy, resource_id: 'other-id' }]));
		const result = await loadList({ locals } as Parameters<typeof loadList>[0]);

		expect(mocks.getSnapshot).toHaveBeenCalledWith(
			'session-1',
			expect.stringMatching(/^\/file\/snapshot\?.*include=access-right/)
		);
		expect(result).toMatchObject({
			payload: { snapshot: { entities: [{ ...metadata, access_policies: [policy] }], cursor: 4 } }
		});
	});

	test('loads the requested file and its own access right without fetching content', async () => {
		mocks.get.mockResolvedValue(Response.json(Action.WRITE));
		const result = await loadDetail({
			locals,
			params: { id: metadata.id }
		} as Parameters<typeof loadDetail>[0]);

		expect(mocks.getEntity).toHaveBeenCalledExactlyOnceWith('session-1', `/file/${metadata.id}`);
		expect(mocks.get).toHaveBeenCalledExactlyOnceWith(
			'session-1',
			`/access/right/resource/${metadata.id}`
		);
		expect(result).toMatchObject({
			payload: {
				snapshot: {
					entities: [{ ...metadata, access_policies: [policy], access_right: Action.WRITE }],
					cursor: 7
				}
			}
		});
	});
});
