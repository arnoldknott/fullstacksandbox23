import '@testing-library/jest-dom/vitest';

import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterAll, beforeAll, expect, test, vi } from 'vitest';

import { Action } from '$lib/accessHandler';
import type { SocketIO } from '$lib/socketio.svelte';
import type { Hierarchy, TextExtended } from '$lib/types';

import LibraryText from './LibraryText.svelte';

vi.mock('svelte/transition', () => ({ slide: () => ({ duration: 0 }) }));
vi.mock('svelte/animate', () => ({ flip: () => ({ duration: 0 }) }));

beforeAll(() => {
	Object.defineProperty(Element.prototype, 'getAnimations', {
		configurable: true,
		value: () => []
	});
});

afterAll(() => {
	Reflect.deleteProperty(Element.prototype, 'getAnimations');
});

const metadata = (title: string, link = `https://example.org/${title}`) =>
	JSON.stringify({ title, author: `${title} author`, link, image: '', alt: '' });

function renderLibraryText() {
	const texts: [TextExtended, Hierarchy][] = (
		[
			['second', 'book', metadata('Second'), 'literature', 2],
			['first', 'book', metadata('First'), 'literature', 1],
			[
				'song',
				'spotify',
				JSON.stringify({ link: 'https://open.spotify.com/embed/track/abc123?si=share' }),
				'literature',
				3
			],
			['broken', 'book', 'not json', 'literature', 4],
			['broken-spotify', 'spotify', 'not json', 'literature', 5],
			['note', 'note', 'Not literature', 'literature', 5],
			['foreign', 'book', metadata('Foreign'), 'other-literature', 0],
			['first-comment', 'comment', 'Great start', 'first', 1],
			['second-comment', 'comment', 'Still great', 'first', 2],
			['song-comment', 'comment', 'Catchy', 'song', 1]
		] as const
	).map(([id, category, content, parent_id, order]) => [
		{ id, category, content, language: 'en', confidential: '' },
		{ parent_id, child_id: id, order }
	]);
	const pending = { id: 'pending', content: '', category: '', confidential: '' };
	const entities = texts.map(([text]) => text);
	// Stands in for the linked selection that the page creates for the literature Text:
	const selections: Record<string, string[]> = {
		literatureEntries: texts
			.filter(([, edge]) => edge.parent_id === 'literature')
			.map(([text]) => text.id)
	};
	const socketio = {
		entities,
		hierarchies: Object.fromEntries(texts.map(([text, edge]) => [text.id, [edge]])),
		getSelectedEntities: (name: string) =>
			entities.filter((entity) => selections[name]?.includes(entity.id)),
		pendingEntities: [pending],
		addPendingAccessPolicy: vi.fn(),
		submitEntity: vi.fn(),
		createPending: vi.fn()
	};
	render(LibraryText, {
		socketio: socketio as unknown as SocketIO<TextExtended>,
		literatureId: 'literature'
	});
	return { socketio, pending };
}

test('renders the selected literature children in link order by category, with comments per entry', () => {
	renderLibraryText();
	const books = within(screen.getByRole('region', { name: 'Books' }));
	const podcasts = within(screen.getByRole('region', { name: 'Podcasts' }));
	const first = books.getByRole('button', { name: /^First/ });
	const second = books.getByRole('button', { name: /^Second/ });
	expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	expect(screen.queryByRole('button', { name: /Foreign/ })).not.toBeInTheDocument();
	expect(screen.queryByText(/Not literature|note entry/)).not.toBeInTheDocument();
	expect(screen.getByLabelText('2 comments')).toHaveTextContent('2');
	expect(podcasts.getByRole('button', { name: '1 comment on Spotify track' })).toBeInTheDocument();
	expect(podcasts.getByTitle('Spotify track')).toHaveAttribute(
		'src',
		'https://open.spotify.com/embed/track/abc123?si=share'
	);
	expect(books.getByText('This book entry could not be read.')).toBeInTheDocument();
	expect(podcasts.queryByText('This book entry could not be read.')).not.toBeInTheDocument();
	expect(podcasts.getByText('This spotify entry could not be read.')).toBeInTheDocument();
	expect(books.queryByText('This spotify entry could not be read.')).not.toBeInTheDocument();
});

test('shows the comments of the opened entry and submits a new one as its public child', async () => {
	const { socketio, pending } = renderLibraryText();
	await fireEvent.click(screen.getByRole('button', { name: /^First/ }));
	expect(screen.getByText('Great start')).toBeInTheDocument();
	expect(screen.queryByText('Catchy')).not.toBeInTheDocument();

	await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: ' Alex ' } });
	const textarea = screen.getByRole('textbox', { name: "What's your take on this book?" });
	await fireEvent.input(textarea, { target: { value: ' Worth reading ' } });
	await fireEvent.keyDown(textarea, { key: 'Enter' });

	expect(pending).toMatchObject({
		content: 'Worth reading',
		category: 'comment',
		confidential: 'Alex'
	});
	expect(socketio.addPendingAccessPolicy).toHaveBeenCalledWith('pending', {
		public: true,
		action: Action.READ
	});
	expect(socketio.submitEntity).toHaveBeenCalledWith(pending, 'first', true);
	expect(socketio.createPending).toHaveBeenCalledOnce();
	expect(textarea).toHaveValue('');
});
