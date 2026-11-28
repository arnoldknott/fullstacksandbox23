import { beforeEach, expect, test, vi } from 'vitest';

import { load } from './+page.server';

const backend = vi.hoisted(() => ({ get: vi.fn(), getSnapshot: vi.fn() }));
vi.mock('$lib/server/apis/backendApi', () => ({ backendAPI: backend }));

const event = {
	url: new URL('https://example.org/presentation/skeleton/develop')
} as Parameters<typeof load>[0];

beforeEach(() => {
	vi.clearAllMocks();
});

test('loads literature messages newest first, even when there is no map question', async () => {
	backend.get.mockResolvedValueOnce(
		Response.json({ questions: [{ id: 'books/1', question: 'skeleton-develop-literature' }] })
	);
	const booksSnapshot = { entities: [{ id: 'book-message' }], cursor: 7 };
	backend.getSnapshot.mockResolvedValueOnce(booksSnapshot);

	expect(await load(event)).toMatchObject({
		payload: { booksSnapshot, mapSnapshot: { entities: [], cursor: 0 } }
	});
	expect(backend.getSnapshot).toHaveBeenCalledWith(
		null,
		'/quiz/message/snapshot?parent-id=books%2F1&include=creation-date&sort=creation-date&direction=desc'
	);
});

test('returns an empty books snapshot without fetching non-literature questions', async () => {
	backend.get.mockResolvedValueOnce(
		Response.json({ questions: [{ id: 'other', question: 'cbs-books' }] })
	);

	expect(await load(event)).toMatchObject({
		payload: { booksSnapshot: { entities: [], cursor: 0 } }
	});
	expect(backend.getSnapshot).not.toHaveBeenCalled();
});
