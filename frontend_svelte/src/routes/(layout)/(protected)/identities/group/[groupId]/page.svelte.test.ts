import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { flushSync } from 'svelte';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { goto } from '$app/navigation';
import type { GroupExtended } from '$lib/types';

import AllIdentities from '../../all/+page.svelte';
import type { PageData as AllPageData } from '../../all/$types';
import GroupPage from './+page.svelte';
import type { PageData } from './$types';

const { clients, ioMock } = vi.hoisted(() => {
	const createClient = () => {
		const handlers = new Map<string, (...args: unknown[]) => void>();
		const emitWithAck = vi.fn(async (_event: string, data: { entity_ids: string[] }) => ({
			accepted: data.entity_ids,
			rejected: []
		}));
		return {
			handlers,
			on: vi.fn((event: string, handler: (...args: unknown[]) => void) =>
				handlers.set(event, handler)
			),
			emit: vi.fn(),
			emitWithAck,
			timeout: vi.fn(() => ({ emitWithAck })),
			disconnect: vi.fn(),
			connected: true
		};
	};
	const clients: ReturnType<typeof createClient>[] = [];
	const ioMock = vi.fn((_url: string, _options: unknown) => {
		const client = createClient();
		clients.push(client);
		return client;
	});
	return { clients, ioMock };
});

vi.mock('socket.io-client', () => ({ io: ioMock }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/state', () => ({
	page: {
		url: new URL('http://localhost/identities/group/selected'),
		params: { groupId: 'selected' },
		data: { session: { sessionId: 'session', loggedIn: false } }
	}
}));
vi.mock('$lib/contexts/sidebar.svelte', () => ({ getOnThisPageLinks: () => [] }));
vi.mock('$lib/userInterface', () => ({ initAccordion: vi.fn(), initOverlay: vi.fn() }));
vi.mock('svelte/transition', () => ({
	slide: () => ({ duration: 0 }),
	crossfade: () => [() => ({ duration: 0 }), () => ({ duration: 0 })]
}));

const backendAPIConfiguration = {
	backendFqdn: 'localhost',
	restApiPath: '/api/v1',
	websocketPath: '/ws/v1',
	socketIOPath: '/socketio/v1'
};
const sharedData = () =>
	({
		backendAPIConfiguration,
		showWelcome: false,
		session: {
			loggedIn: true,
			status: undefined,
			sessionOwnerProvider: undefined,
			microsoftProfile: undefined,
			linkedinProfile: undefined,
			sessionId: 'session',
			currentUser: {
				id: 'admin',
				azure_user_id: null,
				azure_tenant_id: null,
				linkedin_user_id: null,
				is_active: true,
				azure_groups: [],
				azure_token_roles: ['Admin'],
				user_profile: { id: 'profile', user_id: 'admin' },
				user_account: { id: 'account', user_id: 'admin', is_publicAIIuser: false }
			}
		}
	}) satisfies Pick<PageData, 'backendAPIConfiguration' | 'showWelcome' | 'session'>;
const context = new Map([['backendAPIConfiguration', backendAPIConfiguration]]);

const detailData = (category = 'ueber-group'): PageData => {
	const linked: GroupExtended = { id: 'linked', name: 'Linked group', category: 'group' };
	const selected: GroupExtended = {
		id: 'selected',
		name: 'Selected group',
		category,
		child_groups: [linked]
	};
	return {
		...sharedData(),
		thisUeberGroup: selected,
		ueberGroupCursor: 10,
		allGroups: [
			selected,
			linked,
			{ id: 'available', name: 'Available group', category: 'group' },
			{ id: 'other-root', name: 'Other root', category: 'ueber-group' },
			{ id: 'sub', name: 'Sub category', category: 'sub-group' }
		],
		groupCursor: 12,
		linkedMicrosoftUsers: [],
		allMicrosoftUsers: []
	};
};

const allData = () =>
	({
		...sharedData(),
		groups: detailData().allGroups,
		groupCursor: 12,
		microsoftTeams: []
	}) satisfies AllPageData;

const dispatch = (clientIndex: number, event: string, payload?: unknown) => {
	const handler = clients[clientIndex].handlers.get(event);
	if (!handler) throw new Error(`Missing ${event} handler`);
	flushSync(() => handler(payload));
};

beforeEach(() => {
	clients.length = 0;
	vi.clearAllMocks();
});
afterEach(cleanup);

test('lists only ueber-group categories and tracks live category changes', () => {
	render(AllIdentities, { props: { data: allData() }, context });

	expect(
		screen.getByRole('link', { name: 'More information about Selected group' })
	).toHaveAttribute('href', '/identities/group/selected');
	expect(screen.queryByRole('link', { name: 'More information about Available group' })).toBeNull();
	expect(screen.getByRole('link', { name: 'Info about Linked group' })).toHaveAttribute(
		'href',
		'/identities/group/linked'
	);

	dispatch(0, 'status', {
		success: 'linked',
		id: 'available',
		parent_id: 'selected',
		inherit: true
	});
	expect(clients[0].emit).toHaveBeenCalledWith('read', 'selected');
	dispatch(0, 'transferred', {
		id: 'selected',
		child_groups: [{ id: 'linked' }, { id: 'available' }]
	});
	expect(screen.getByRole('link', { name: 'Info about Available group' })).toBeTruthy();
	dispatch(0, 'transferred', { id: 'linked', category: 'sub-group' });
	expect(screen.queryByRole('link', { name: 'Info about Linked group' })).toBeNull();
	dispatch(0, 'transferred', { id: 'selected', category: 'group' });
	expect(screen.queryByRole('link', { name: 'More information about Selected group' })).toBeNull();
	dispatch(0, 'transferred', { id: 'available', category: 'ueber-group' });
	expect(screen.getByRole('link', { name: 'More information about Available group' })).toBeTruthy();
});

test.each(['Admin', 'User'])(
	'allows %s to create roots but restricts deletion to Admin',
	async (role) => {
		const data = allData();
		data.session.currentUser.azure_token_roles = [role];
		render(AllIdentities, { props: { data }, context });

		await fireEvent.click(screen.getByRole('button', { name: 'Create Ueber Group' }));
		expect(
			screen.queryByRole('textbox', { name: 'Category', hidden: true })
		).not.toBeInTheDocument();
		await fireEvent.input(screen.getByRole('textbox', { name: 'Name', hidden: true }), {
			target: { value: `${role} root` }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Send Icon Button', hidden: true }));
		expect(clients[0].emit).toHaveBeenCalledWith(
			'submit',
			expect.objectContaining({
				payload: expect.objectContaining({ name: `${role} root`, category: 'ueber-group' })
			})
		);
		expect(
			Boolean(screen.queryByRole('button', { name: 'Delete Ueber Group Selected group' }))
		).toBe(role === 'Admin');
	}
);

test.each(['ueber-group', 'group'])(
	'loads a %s detail with an unscoped Group snapshot and excludes self and other categories',
	async (category) => {
		const data = detailData(category);
		render(GroupPage, { props: { data }, context });
		const available = within(document.getElementById('existing-groups')!);
		expect(available.getByText('Available group')).toBeTruthy();
		expect(available.queryByText('Selected group')).toBeNull();
		expect(available.queryByText('Other root')).toBeNull();
		expect(available.queryByText('Sub category')).toBeNull();
		expect(
			within(document.getElementById('linked-groups')!).getByText('Linked group')
		).toBeTruthy();
		expect(ioMock.mock.calls.every(([url]) => url.endsWith('/group'))).toBe(true);
		for (const [, options] of ioMock.mock.calls) {
			expect(options).toEqual(
				expect.objectContaining({ query: expect.objectContaining({ 'data-on-connect': 'false' }) })
			);
			expect(options).not.toEqual(
				expect.objectContaining({
					query: expect.objectContaining({ 'parent-id': expect.anything() })
				})
			);
		}
		dispatch(1, 'connect');
		await waitFor(() =>
			expect(clients[1].emitWithAck).toHaveBeenCalledWith('subscribe', {
				entity_ids: data.allGroups.map((group) => group.id),
				cursor: 12
			})
		);

		dispatch(0, 'transferred', { id: 'unrelated', name: 'Unrelated group', category: 'group' });
		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Selected group');
		dispatch(1, 'transferred', { id: 'available', category: 'sub-group' });
		expect(available.queryByText('Available group')).toBeNull();
		dispatch(1, 'transferred', { id: 'available', category: 'group' });
		expect(available.getByText('Available group')).toBeTruthy();
	}
);

test('links with the chosen inheritance and returns an unlinked group to the available list', async () => {
	const data = detailData();
	render(GroupPage, { props: { data }, context });
	const available = document.getElementById('existing-groups')!;
	await fireEvent.click(available.querySelector('input[type="checkbox"]')!);
	await fireEvent.click(within(available).getByText('Available group').closest('button')!);
	expect(clients[1].emit).toHaveBeenCalledWith('link', {
		child_id: 'available',
		parent_id: 'selected',
		inherit: false
	});

	dispatch(0, 'status', {
		success: 'linked',
		id: 'available',
		parent_id: 'selected',
		inherit: false
	});
	expect(clients[0].emit).toHaveBeenCalledWith('read', 'selected');
	dispatch(0, 'transferred', {
		...data.thisUeberGroup,
		child_groups: data.allGroups.filter((group) => ['linked', 'available'].includes(group.id))
	});
	expect(within(available).queryByText('Available group')).toBeNull();
	await fireEvent.click(screen.getByRole('button', { name: 'Unlink Available group' }));
	expect(clients[1].emit).toHaveBeenCalledWith('unlink', {
		child_id: 'available',
		parent_id: 'selected'
	});
	dispatch(0, 'status', { success: 'unlinked', id: 'available', parent_id: 'selected' });
	dispatch(0, 'transferred', data.thisUeberGroup);
	expect(within(available).getByText('Available group')).toBeTruthy();
});

test('creates single and multiple group-category children with their parent and inheritance', async () => {
	render(GroupPage, { props: { data: detailData() }, context });
	const name = screen.getByRole('textbox', { name: 'Name' });
	const label = screen.getByRole('textbox', { name: 'Label' });
	const send = screen.getByRole('button', { name: 'Send Icon Button' });
	expect(screen.queryByRole('textbox', { name: 'Category' })).not.toBeInTheDocument();
	await fireEvent.input(name, { target: { value: 'New child' } });
	await fireEvent.input(label, { target: { value: 'member' } });
	await fireEvent.click(send);
	expect(clients[1].emit).toHaveBeenNthCalledWith(
		1,
		'submit',
		expect.objectContaining({
			payload: expect.objectContaining({ name: 'New child', category: 'group' }),
			parent_id: 'selected',
			inherit: true,
			label: 'member'
		})
	);
	await fireEvent.click(screen.getByRole('checkbox', { name: 'Add multiple groups with suffix' }));
	await fireEvent.click(document.getElementById('existing_group-inherit')!);
	await fireEvent.input(label, { target: { value: 'batch-member' } });
	await fireEvent.click(send);
	expect(
		screen.getByText('Create one group at a time when assigning a parent-specific label.')
	).toHaveAttribute('role', 'alert');
	expect(clients[1].emit).toHaveBeenCalledTimes(1);
	await fireEvent.input(label, { target: { value: '' } });
	await fireEvent.input(name, { target: { value: 'Batch' } });
	await fireEvent.click(send);
	for (const [index, suffix] of [1, 2].entries()) {
		expect(clients[1].emit).toHaveBeenNthCalledWith(
			index + 2,
			'submit',
			expect.objectContaining({
				payload: expect.objectContaining({ name: `Batch_${suffix}`, category: 'group' }),
				parent_id: 'selected'
			})
		);
		expect(clients[1].emit.mock.calls[index + 1][1]).not.toHaveProperty('inherit');
	}
});

test('edits and deletes an ordinary categorized Group through the Group connection', async () => {
	const data = detailData('group');
	render(GroupPage, { props: { data }, context });
	await fireEvent.click(screen.getByRole('button', { name: 'Edit Group' }));
	await fireEvent.input(screen.getByPlaceholderText('Name the Group'), {
		target: { value: 'Renamed group' }
	});
	await fireEvent.click(screen.getByRole('button', { name: 'Update Group' }));
	expect(clients[0].emit).toHaveBeenCalledWith(
		'submit',
		expect.objectContaining({
			payload: { id: 'selected', name: 'Renamed group', category: 'group' }
		})
	);
	await fireEvent.click(screen.getByRole('button', { name: 'Delete Group' }));
	expect(clients[0].emit).toHaveBeenCalledWith('delete', 'selected');
	dispatch(0, 'deleted', 'selected');
	expect(goto).toHaveBeenLastCalledWith('/identities/all');
});
