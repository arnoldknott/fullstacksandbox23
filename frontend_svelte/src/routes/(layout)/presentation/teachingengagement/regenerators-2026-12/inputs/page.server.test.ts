import { beforeEach, describe, expect, test, vi } from 'vitest';

import { load } from './+page.server';

const backend = vi.hoisted(() => ({ get: vi.fn(), getEntity: vi.fn(), getSnapshot: vi.fn() }));
vi.mock('$lib/server/apis/backendApi', () => ({ backendAPI: backend }));

const questions = [
	{ id: 'state', question: 'regenerators-presentation-state-declaration' },
	{ id: 'names', question: 'regenerators-names' },
	{ id: 'declaration/paragraphs', question: 'regenerators-declaration' },
	{ id: 'comments', question: 'regenerators-comments' }
];
const declarationSnapshot = {
	entities: [{ id: 'paragraph', content: 'A shared declaration.', confidential: 'Alex' }],
	cursor: 81
};
const commentsSnapshot = {
	entities: [{ id: 'comment', content: JSON.stringify({ votes: 0, comment: 'A question' }) }],
	cursor: 82
};
const event = {
	url: new URL('https://example.org/presentation/teachingengagement/regenerators-2026-12/inputs')
} as Parameters<typeof load>[0];

beforeEach(() => {
	vi.clearAllMocks();
	backend.get.mockImplementation(async () => Response.json({ questions }));
	backend.getEntity.mockResolvedValue({ entity: questions[0], cursor: 42 });
	backend.getSnapshot.mockImplementation(async (_sessionId, path) =>
		path.includes('parent-id=declaration%2Fparagraphs&') ? declarationSnapshot : commentsSnapshot
	);
});

describe('Mobile inputs loading', () => {
	test('loads declaration and comments snapshots with separate cursors and question identifiers', async () => {
		expect(await load(event)).toMatchObject({
			presentationUrl: '/presentation/teachingengagement/regenerators-2026-12',
			inputQuestions: {
				'regenerators-names': 'names',
				'regenerators-declaration': 'declaration/paragraphs',
				'regenerators-comments': 'comments'
			},
			stateSnapshot: { entities: [questions[0]], cursor: 42 },
			declarationSnapshot,
			commentsSnapshot
		});
		expect(backend.getEntity).toHaveBeenCalledExactlyOnceWith(null, '/quiz/question/state');
		expect(backend.getSnapshot).toHaveBeenCalledTimes(2);
		expect(backend.getSnapshot).toHaveBeenCalledWith(
			null,
			'/quiz/message/snapshot?parent-id=declaration%2Fparagraphs&include=creation-date&include=last-modified-date&sort=last-modified-date&direction=asc'
		);
		expect(backend.getSnapshot).toHaveBeenCalledWith(
			null,
			'/quiz/message/snapshot?parent-id=comments&include=creation-date&sort=creation-date&direction=desc'
		);
	});

	test('keeps declaration optional when loading presentations without its question', async () => {
		backend.get.mockImplementation(async () =>
			Response.json({
				questions: questions.filter((question) => question.question !== 'regenerators-declaration')
			})
		);
		expect(await load(event)).toMatchObject({
			inputQuestions: { 'regenerators-declaration': undefined },
			declarationSnapshot: { entities: [], cursor: 0 },
			commentsSnapshot
		});
		expect(backend.getSnapshot).toHaveBeenCalledExactlyOnceWith(
			null,
			'/quiz/message/snapshot?parent-id=comments&include=creation-date&sort=creation-date&direction=desc'
		);
	});

	test('keeps empty snapshots when the presentation has no questions', async () => {
		backend.get.mockImplementation(async () => Response.json({}));
		expect(await load(event)).toMatchObject({
			stateSnapshot: { entities: [], cursor: 0 },
			declarationSnapshot: { entities: [], cursor: 0 },
			commentsSnapshot: { entities: [], cursor: 0 }
		});
		expect(backend.getEntity).not.toHaveBeenCalled();
		expect(backend.getSnapshot).not.toHaveBeenCalled();
	});
});
