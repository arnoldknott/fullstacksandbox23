import { beforeEach, describe, expect, test, vi } from 'vitest';

import { IdentityProvider } from '$lib/identityProvider';

import { actions, load } from './+page.server';

const backend = vi.hoisted(() => ({ get: vi.fn(), getSnapshot: vi.fn(), post: vi.fn() }));
vi.mock('$lib/server/apis/backendApi', () => ({ backendAPI: backend }));

const url = new URL('https://example.org/presentation/skeleton/develop/inputs');
const presentation = {
	id: 'presentation',
	text_children: [{ id: 'literature' }],
	hierarchies: [{ parent_id: 'presentation', child_id: 'literature', label: 'literature' }]
};
const microsoftSession = {
	loggedIn: true,
	sessionId: 'session',
	sessionOwnerProvider: IdentityProvider.MICROSOFT
};
const book = (title: string, link: string) => ({
	title,
	author: 'Author',
	link,
	image: '',
	alt: ''
});
const existingEntry = (
	id: string,
	metadata: object,
	parentId = 'literature',
	category = 'book',
	order?: number
) => ({
	id,
	category,
	content: JSON.stringify(metadata),
	hierarchies: [{ parent_id: parentId, child_id: id, order }]
});

function submit(
	entries: string,
	locals: object = { sessionData: microsoftSession },
	category = 'book'
) {
	const body = new FormData();
	body.set('category', category);
	body.set('entries', entries);
	return actions.default({
		request: new Request(url, { method: 'POST', body }),
		url,
		locals
	} as unknown as Parameters<typeof actions.default>[0]);
}

beforeEach(() => {
	vi.clearAllMocks();
	backend.get.mockImplementation(async () => Response.json(presentation));
	backend.getSnapshot.mockResolvedValue({ entities: [], cursor: 0 });
	backend.post.mockImplementation(async () => new Response(null, { status: 201 }));
});

describe('existing literature entries', () => {
	test('loads direct children in link order and returns arrays ready to import', async () => {
		const first = book('First "book"', 'https://example.org/first');
		const second = book('Second book', 'https://example.org/second');
		const spotify = 'https://open.spotify.com/embed/episode/example?si=share';
		backend.getSnapshot.mockResolvedValue({
			entities: [
				existingEntry('second', second, 'literature', 'book', 2),
				existingEntry('spotify', { link: spotify }, 'literature', 'spotify'),
				existingEntry('elsewhere', second, 'other'),
				existingEntry('first', { ...first, id: 'legacy' }, 'literature', 'book', 1),
				existingEntry('broken', { title: 'Missing fields' })
			],
			cursor: 0
		});

		const data = await load({
			url,
			locals: { sessionData: microsoftSession }
		} as Parameters<typeof load>[0]);

		expect(backend.getSnapshot).toHaveBeenCalledExactlyOnceWith(
			'session',
			'/text/snapshot?parent-id=literature'
		);
		expect(data).toMatchObject({ invalid: { book: 1, spotify: 0 } });
		expect(data).toHaveProperty('existing', { book: [first, second], spotify: [spotify] });
	});

	test('does not fetch saved entries without a Microsoft session', async () => {
		const data = await load({ url, locals: {} } as Parameters<typeof load>[0]);

		expect(data).toMatchObject({ microsoftSession: false });
		expect(data).not.toHaveProperty('existing');
		expect(backend.getSnapshot).not.toHaveBeenCalled();
	});
});

describe('literature import', () => {
	test.each([
		['without a session', undefined],
		[
			'for LinkedIn users',
			{ ...microsoftSession, sessionOwnerProvider: IdentityProvider.LINKEDIN }
		],
		['for logged out Microsoft sessions', { ...microsoftSession, loggedIn: false }]
	])('is rejected %s', async (_case, sessionData) => {
		expect(await submit('[]', { sessionData })).toMatchObject({ status: 403 });
		expect(backend.get).not.toHaveBeenCalled();
		expect(backend.post).not.toHaveBeenCalled();
	});

	test('imports a pasted JavaScript array in order, without ids and without duplicate links', async () => {
		backend.getSnapshot.mockResolvedValue({
			entities: [
				existingEntry('known', book('Known', 'https://example.org/known')),
				existingEntry('elsewhere', book('Elsewhere', 'https://example.org/elsewhere'), 'other')
			],
			cursor: 0
		});

		const result = await submit(`[
			{ id: 'first', title: ' First ', author: 'Author', link: 'https://example.org/first', image: '', alt: '' },
			{ id: 'known', title: 'Known', author: 'Author', link: 'https://example.org/known', image: '#', alt: '' },
			{ title: "Elsewhere", author: 'Author', link: 'https://example.org/elsewhere', image: '', alt: '', },
			{ title: 'Again', author: 'Author', link: 'https://example.org/first', image: '', alt: '' },
		]`);

		expect(result).toEqual({ created: 2, skipped: 2 });
		expect(backend.getSnapshot).toHaveBeenCalledWith(
			'session',
			'/text/snapshot?parent-id=literature'
		);
		expect(backend.post).toHaveBeenCalledTimes(2);
		const posts = backend.post.mock.calls.map(([sessionId, path, body]) => ({
			sessionId,
			path,
			body: JSON.parse(body)
		}));
		expect(posts.map(({ sessionId, path }) => [sessionId, path])).toEqual(
			Array(2).fill([
				'session',
				'/text?parent-id=literature&inherit=true&public=true&public-action=connect'
			])
		);
		expect(posts.map(({ body }) => ({ ...body, content: JSON.parse(body.content) }))).toEqual([
			{
				category: 'book',
				language: 'en',
				content: book('First', 'https://example.org/first')
			},
			{
				category: 'book',
				language: 'en',
				content: book('Elsewhere', 'https://example.org/elsewhere')
			}
		]);
	});

	test('imports Spotify links from a plain array as embed links, skipping share and embed duplicates', async () => {
		const embed =
			'https://open.spotify.com/embed/episode/54y6QqXOFMOcFn0vOkj32B?si=469510dd65bb4afd';
		backend.getSnapshot.mockResolvedValue({
			entities: [
				existingEntry(
					'known',
					{ link: 'https://open.spotify.com/embed/track/known' },
					'literature',
					'spotify'
				)
			],
			cursor: 0
		});

		const result = await submit(
			`['${embed}', 'https://open.spotify.com/intl-de/track/known?si=share', ' ${embed} ']`,
			undefined,
			'spotify'
		);

		expect(result).toEqual({ created: 1, skipped: 2 });
		expect(backend.post).toHaveBeenCalledOnce();
		expect(JSON.parse(backend.post.mock.calls[0][2])).toEqual({
			category: 'spotify',
			language: 'en',
			content: JSON.stringify({ link: embed })
		});
	});

	test('rejects Spotify entries that are not open.spotify.com links', async () => {
		expect(
			await submit(`['https://example.org/track/abc', { title: 'Song' }]`, undefined, 'spotify')
		).toMatchObject({
			status: 400,
			data: {
				problems: [
					expect.stringMatching(/^Entry 1: must be an https:\/\/open\.spotify\.com link/),
					expect.stringMatching(/^Entry 2: must be an https:\/\/open\.spotify\.com link/)
				]
			}
		});
		expect(backend.post).not.toHaveBeenCalled();
	});

	test('rejects the whole batch when an entry is invalid', async () => {
		const result = await submit(
			JSON.stringify([
				book('Valid', 'https://example.org/valid'),
				{ ...book('', 'https://example.org/untitled') },
				{ ...book('Script', 'javascript:alert(1)') }
			])
		);

		expect(result).toMatchObject({
			status: 400,
			data: {
				error: 'Nothing was imported.',
				problems: ['Entry 2: needs a title', 'Entry 3: link must be an http(s) URL']
			}
		});
		expect(backend.post).not.toHaveBeenCalled();
	});

	test('rejects unparsable input before any write', async () => {
		expect(await submit('[{ title: }]')).toMatchObject({
			status: 400,
			data: { error: expect.stringContaining('could not be parsed') }
		});
		expect(backend.post).not.toHaveBeenCalled();
	});

	test('reports backend failures instead of claiming success', async () => {
		backend.post
			.mockResolvedValueOnce(new Response(null, { status: 201 }))
			.mockResolvedValueOnce(new Response(null, { status: 500 }));

		expect(
			await submit(
				JSON.stringify([
					book('Saved', 'https://example.org/saved'),
					book('Lost', 'https://example.org/lost')
				])
			)
		).toMatchObject({
			status: 502,
			data: { created: 1, skipped: 0, problems: ['Entry 2 (Lost): 500'] }
		});
	});
});
