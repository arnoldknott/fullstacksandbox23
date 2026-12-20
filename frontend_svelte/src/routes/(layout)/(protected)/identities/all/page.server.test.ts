import { beforeEach, expect, test, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ getSnapshot: vi.fn(), getAttachedTeams: vi.fn() }));
vi.mock('$lib/server/apis/backendApi', () => ({ backendAPI: mocks }));
vi.mock('$lib/server/apis/msgraph', () => ({ microsoftGraph: mocks }));

import { load } from './+page.server';

beforeEach(() => {
	vi.resetAllMocks();
});

test('loads all authorized Group categories for live filtering and retains provider teams', async () => {
	const groups = [
		{ id: 'root', name: 'Root', category: 'ueber-group' },
		{ id: 'child', name: 'Child', category: 'group' },
		{ id: 'other', name: 'Other', category: 'sub-group' }
	];
	mocks.getSnapshot.mockResolvedValue({ entities: groups, cursor: 12 });
	mocks.getAttachedTeams.mockResolvedValue([{ id: 'team', displayName: 'Team' }]);

	const result = await load({
		locals: {
			sessionData: {
				sessionId: 'session',
				currentUser: { azure_token_groups: ['provider-group'] }
			}
		}
	} as never);

	expect(mocks.getSnapshot).toHaveBeenCalledExactlyOnceWith(
		'session',
		'/group/snapshot?include=creation-date&sort=creation-date&direction=desc'
	);
	expect(mocks.getAttachedTeams).toHaveBeenCalledExactlyOnceWith('session', ['provider-group']);
	expect(result).toEqual({
		groups,
		groupCursor: 12,
		microsoftTeams: [{ id: 'team', displayName: 'Team' }]
	});
});

test('propagates Group snapshot failures', async () => {
	mocks.getSnapshot.mockRejectedValue({ status: 403 });
	await expect(
		load({
			locals: { sessionData: { sessionId: 'session', currentUser: {} } }
		} as never)
	).rejects.toMatchObject({ status: 403 });
});
