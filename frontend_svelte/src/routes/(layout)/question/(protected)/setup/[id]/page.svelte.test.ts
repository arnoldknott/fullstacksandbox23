import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { Action, IdentityType, PUBLIC_IDENTITY_ID } from '$lib/accessHandler';

import QuestionSetup from './+page.svelte';
import type { PageData } from './$types';

const { emitMessage } = vi.hoisted(() => ({ emitMessage: vi.fn() }));
vi.mock('socket.io-client', () => ({
	io: (url: string) => ({
		on: vi.fn(),
		disconnect: vi.fn(),
		emit: url.endsWith('/message') ? emitMessage : vi.fn()
	})
}));
vi.mock('$lib/contexts/sidebar.svelte', () => ({ getOnThisPageLinks: () => [] }));
vi.mock('$lib/userInterface', () => ({
	initDropdown: vi.fn(),
	initOverlay: vi.fn(),
	initTabs: vi.fn(),
	initTooltip: vi.fn()
}));
vi.mock('svelte/animate', () => ({ flip: () => ({ duration: 0 }) }));
vi.mock('svelte/transition', () => ({
	fade: () => ({ duration: 0 }),
	slide: () => ({ duration: 0 })
}));

const backendAPIConfiguration = {
	backendFqdn: 'localhost',
	restApiPath: '/api/v1',
	websocketPath: '/ws/v1',
	socketIOPath: '/socketio/v1'
};

const renderPage = () => {
	const data = {
		backendAPIConfiguration,
		showWelcome: false,
		questionsData: {
			questions: { id: 'question', question: 'A question', language: 'en' },
			identities: [
				{ id: 'group', name: 'Group', type: IdentityType.GROUP },
				{ id: PUBLIC_IDENTITY_ID, name: 'All users', type: IdentityType.PUBLIC }
			],
			messages: [
				{
					id: 'owned',
					content: 'Owned answer',
					language: 'en',
					access_right: Action.OWN,
					access_policies: [{ resource_id: 'owned', identity_id: 'group', action: Action.READ }]
				},
				{ id: 'other', content: 'Other answer', language: 'en', access_right: Action.WRITE }
			],
			numericals: [],
			questionCursor: 1,
			messageCursor: 2,
			numericalCursor: 0
		}
	} satisfies PageData;
	render(QuestionSetup, {
		props: { data },
		context: new Map([['backendAPIConfiguration', backendAPIConfiguration]])
	});
};

const chooseAccess = async (container: HTMLElement, identity: string, action: Action) => {
	const item = within(container).getByLabelText(identity).closest('li');
	if (!item) throw new Error(`Missing share option for ${identity}`);
	await fireEvent.click(within(item).getByRole('button', { name: action }));
};

beforeEach(() => {
	emitMessage.mockClear();
	vi.stubGlobal('HSDropdown', { close: vi.fn() });
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe = vi.fn();
			disconnect = vi.fn();
		}
	);
});

afterEach(() => {
	vi.unstubAllGlobals();
});

test('submits the chosen message access and starts the next draft with independent defaults', async () => {
	renderPage();
	const sharing = await screen.findByRole('list', { name: 'New message sharing' });
	const inherit = screen.getByRole('checkbox', { name: 'Inherit access from the question' });
	const body = screen.getByRole('textbox', { name: 'Message Answer' });
	const send = screen.getByRole('button', { name: 'Send message answer' });

	await chooseAccess(sharing, 'Group', Action.WRITE);
	await fireEvent.click(inherit);
	await fireEvent.input(body, { target: { value: 'Group answer' } });
	await fireEvent.click(send);
	expect(emitMessage).toHaveBeenLastCalledWith('submit', {
		payload: { id: expect.any(String), content: 'Group answer', language: 'en' },
		parent_id: 'question',
		access_policies: [
			{ resource_id: expect.any(String), identity_id: 'group', action: 'write', public: false }
		]
	});

	expect(inherit).toBeChecked();
	await fireEvent.input(body, { target: { value: 'Default answer' } });
	await fireEvent.click(send);
	expect(emitMessage).toHaveBeenLastCalledWith('submit', {
		payload: { id: expect.any(String), content: 'Default answer', language: 'en' },
		parent_id: 'question',
		inherit: true
	});
});

test('only owners can change a saved message grant through its share menu', async () => {
	renderPage();
	const owned = await screen.findByRole('row', { name: /Owned answer/ });
	const other = screen.getByRole('row', { name: /Other answer/ });
	expect(within(other).queryByRole('button', { name: 'Share with' })).toBeNull();
	await fireEvent.click(within(owned).getByRole('button', { name: 'Share with' }));
	await chooseAccess(owned, 'Group', Action.CONNECT);
	expect(emitMessage).toHaveBeenCalledWith('share', {
		resource_id: 'owned',
		identity_id: 'group',
		action: 'read',
		new_action: 'connect',
		public: false
	});
});
