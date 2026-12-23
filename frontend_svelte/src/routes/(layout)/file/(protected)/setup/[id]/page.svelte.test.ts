import { render } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';

import { goto } from '$app/navigation';
import type { FileExtended } from '$lib/types';

import Page from './+page.svelte';
import type { PageData } from './$types';

const { handlers } = vi.hoisted(() => ({
	handlers: new Map<string, (payload: unknown) => void>()
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/socketio.svelte', () => ({
	SocketIO: class {
		entities: FileExtended[];
		accessRights = {};
		client = {
			on: (event: string, handler: (payload: unknown) => void) => handlers.set(event, handler),
			disconnect: vi.fn()
		};

		constructor(_: unknown, { snapshot }: { snapshot: { entities: FileExtended[] } }) {
			this.entities = snapshot.entities;
		}
	}
}));

const report: FileExtended = {
	id: 'file-1',
	name: 'report.pdf',
	media_type: 'application/pdf',
	size: 512,
	category: null,
	language: null
};

const data = {
	session: { loggedIn: true, sessionId: 'session-1' },
	payload: { snapshot: { entities: [report], cursor: 0 }, identities: [] }
} as unknown as PageData;

test('returns to all files once this file is deleted', () => {
	render(Page, { data });

	handlers.get('deleted')!('other-file');
	expect(goto).not.toHaveBeenCalled();

	handlers.get('deleted')!('file-1');
	expect(goto).toHaveBeenCalledWith('/file/setup');
});
