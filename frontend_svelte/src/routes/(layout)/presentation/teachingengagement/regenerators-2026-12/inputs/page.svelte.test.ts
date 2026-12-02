import '@testing-library/jest-dom/vitest';

import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';

import { goto } from '$app/navigation';
import { page } from '$app/state';
import type { MessageExtended, QuestionExtended } from '$lib/types';

import InputsPage from './+page.svelte';
import type { PageData } from './$types';

const mock = vi.hoisted(() => ({
	state: undefined as { entities: (QuestionExtended | MessageExtended)[] } | undefined,
	declaration: undefined as
		| {
				entities: (QuestionExtended | MessageExtended)[];
				client: { disconnect: ReturnType<typeof vi.fn> };
		  }
		| undefined,
	comments: undefined as { entities: (QuestionExtended | MessageExtended)[] } | undefined,
	configurations: [] as Array<{ submitOnly?: boolean; snapshot?: unknown }>,
	createSortedSelection: vi.fn(),
	getSelectedEntities: vi.fn(),
	submitted: vi.fn()
}));
const floatingMock = vi.hoisted(() => ({
	resolvePosition: undefined as ((position: { x: number; y: number }) => void) | undefined,
	cleanup: vi.fn(),
	options: undefined as { animationFrame?: boolean } | undefined
}));

vi.mock('$app/state', async () => {
	const { SvelteURL } = await import('svelte/reactivity');
	return {
		page: {
			url: new SvelteURL(
				'https://example.org/presentation/test/inputs?input=regenerators-comments&debug=true'
			)
		}
	};
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(async (url: URL) => {
		const { page } = await import('$app/state');
		page.url.href = url.href;
	})
}));
vi.mock('svelte/transition', () => ({
	crossfade: () => [() => () => ({ duration: 0 }), () => () => ({ duration: 0 })],
	fade: () => ({ duration: 0 }),
	fly: () => ({ duration: 0 }),
	slide: () => ({ duration: 0 })
}));
vi.mock('svelte/animate', () => ({ flip: () => ({ duration: 0 }) }));
vi.mock('$lib/userInterface', () => ({ initTooltip: vi.fn() }));
vi.mock('emoji-picker-element', () => ({}));
vi.mock('@floating-ui/dom', () => ({
	autoUpdate: vi.fn(
		(
			_reference: Element,
			_floating: Element,
			update: () => void,
			options: { animationFrame?: boolean }
		) => {
			floatingMock.options = options;
			update();
			return floatingMock.cleanup;
		}
	),
	computePosition: vi.fn(
		() =>
			new Promise<{ x: number; y: number }>((resolve) => {
				floatingMock.resolvePosition = resolve;
			})
	),
	flip: vi.fn(() => ({})),
	offset: vi.fn(() => ({})),
	shift: vi.fn(() => ({}))
}));
vi.mock('$lib/socketio.svelte', () => ({
	SocketIO: class {
		parentId?: string;
		entities = $state<(QuestionExtended | MessageExtended)[]>([]);
		pendingEntities = [{ id: 'new_message', content: '', confidential: '' }];
		client = { on: vi.fn(), disconnect: vi.fn() };
		constructor(
			connection: { namespace: string; parentId?: string },
			configuration: {
				snapshot?: { entities: (QuestionExtended | MessageExtended)[] };
				submitOnly?: boolean;
			}
		) {
			this.parentId = connection.parentId;
			mock.configurations.push(configuration);
			this.entities = configuration.snapshot?.entities ?? [];
			if (connection.namespace === '/question') mock.state = this;
			if (connection.parentId === 'declaration-question') mock.declaration = this;
			if (connection.parentId === 'comments-question') mock.comments = this;
		}
		createSortedSelection = mock.createSortedSelection;
		getSelectedEntities(selection: string) {
			mock.getSelectedEntities(selection);
			return this.entities;
		}
		addPendingAccessPolicy = vi.fn();
		submitEntity(pending: { content: string; confidential: string }, parentId: string) {
			mock.submitted({ ...pending }, parentId);
		}
		createPending() {
			this.pendingEntities = [{ id: 'new_message', content: '', confidential: '' }];
		}
	}
}));

function renderInputs(
	stateQuestion = 'regenerators-presentation-state-comments',
	comments: MessageExtended[] = [],
	declaration: MessageExtended[] = []
) {
	const question = {
		id: 'state-question',
		question: stateQuestion,
		language: 'en'
	} as QuestionExtended;
	return render(InputsPage, {
		data: {
			presentationUrl: '/presentation/test',
			inputQuestions: {
				'regenerators-names': 'names-question',
				'regenerators-places': 'map-question',
				'regenerators-books': 'books-question',
				'regenerators-comments': 'comments-question',
				'regenerators-declaration': 'declaration-question'
			},
			stateSnapshot: { entities: [question], cursor: 42 },
			commentsSnapshot: { entities: comments, cursor: 43 },
			declarationSnapshot: { entities: declaration, cursor: 44 }
		} as unknown as PageData
	});
}

beforeEach(() => {
	mock.state = undefined;
	mock.comments = undefined;
	mock.declaration = undefined;
	mock.configurations = [];
	mock.createSortedSelection.mockClear();
	mock.getSelectedEntities.mockClear();
	mock.submitted.mockClear();
	floatingMock.resolvePosition = undefined;
	floatingMock.cleanup.mockClear();
	floatingMock.options = undefined;
	vi.mocked(goto).mockClear();
	page.url.href =
		'https://example.org/presentation/test/inputs?input=regenerators-comments&debug=true';
	Object.defineProperty(Element.prototype, 'getAnimations', {
		configurable: true,
		value: () => []
	});
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe() {}
			disconnect() {}
		}
	);
});

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

describe('Mobile inputs page', () => {
	test('submits a name once to regenerators-names, only in the confidential attribute', async () => {
		page.url.searchParams.set('input', 'regenerators-names');
		renderInputs('regenerators-presentation-state-names');
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: ' Alex ' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(mock.submitted).toHaveBeenCalledExactlyOnceWith(
			expect.objectContaining({ content: '', confidential: 'Alex' }),
			'names-question'
		);
		expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Next input' })).toBeDisabled();
		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		expect(screen.getByLabelText('Name:')).toHaveValue(' Alex ');
		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(mock.submitted).toHaveBeenCalledOnce();
	});

	test('anonymous participants skip the names answer on the initial names step', async () => {
		page.url.searchParams.set('input', 'regenerators-names');
		renderInputs('regenerators-presentation-state-names');
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: '   ' } });
		expect(screen.queryByRole('checkbox', { name: 'Anonymous' })).not.toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(mock.submitted).not.toHaveBeenCalled();
		expect(screen.getByText(/\bAnonymous$/)).toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();
	});

	test('opens the real map popup and submits a place with its name only in confidential', async () => {
		page.url.searchParams.set('input', 'regenerators-places');
		const view = renderInputs();
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: 'Alex' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		await vi.waitFor(() =>
			expect(view.container.querySelector('.leaflet-container')).not.toBeNull()
		);
		await fireEvent.click(view.container.querySelector('.leaflet-container')!, {
			clientX: 100,
			clientY: 100
		});
		const textarea = await screen.findByLabelText('How do you connect to this place?');
		const emojiButton = screen.getByRole('button', { name: 'Emoji Picker' });
		const popover = document.getElementById(emojiButton.getAttribute('popovertarget')!)!;
		expect(popover).toHaveAttribute('popover', 'auto');
		expect(emojiButton).toHaveAttribute('type', 'button');
		expect(popover).toHaveClass('invisible');
		const toggleEvent = new Event('toggle');
		Object.defineProperty(toggleEvent, 'newState', { value: 'open' });
		popover.dispatchEvent(toggleEvent);
		expect(floatingMock.options).toEqual({ animationFrame: true });
		expect(popover).toHaveClass('invisible');
		floatingMock.resolvePosition?.({ x: 123, y: 234 });
		await vi.waitFor(() => expect(popover).not.toHaveClass('invisible'));
		expect(popover.style.left).toBe('123px');
		expect(popover.style.top).toBe('234px');
		const hidePopover = vi.fn();
		Object.defineProperty(popover, 'hidePopover', { value: hidePopover, configurable: true });
		popover.querySelector('emoji-picker')!.dispatchEvent(
			new CustomEvent('emoji-click', {
				bubbles: true,
				detail: { unicode: '🌍' }
			})
		);
		await vi.waitFor(() => expect(emojiButton).toHaveTextContent('🌍'));
		expect(hidePopover).toHaveBeenCalledOnce();
		expect(screen.getByLabelText('Name:')).toHaveValue('Alex');
		await fireEvent.input(textarea, { target: { value: 'My home town' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		expect(mock.submitted).toHaveBeenLastCalledWith(
			expect.objectContaining({ confidential: 'Alex' }),
			'map-question'
		);
		const content = JSON.parse(mock.submitted.mock.lastCall![0].content);
		expect(content).toEqual({
			emoji: '🌍',
			text: 'My home town',
			coords: { lat: expect.any(Number), lng: expect.any(Number) }
		});
		expect(content).not.toHaveProperty('name');
		expect(content).not.toHaveProperty('marker');
	});

	test('asks once and reuses the name across comment and book submissions', async () => {
		renderInputs();
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: 'Alex' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument();
		await fireEvent.input(screen.getByRole('textbox', { name: /Type your inputs here/ }), {
			target: { value: 'My question' }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		expect(mock.submitted).toHaveBeenLastCalledWith(
			expect.objectContaining({
				content: JSON.stringify({ votes: 0, comment: 'My question' }),
				confidential: 'Alex'
			}),
			'comments-question'
		);
		await fireEvent.click(screen.getByRole('button', { name: 'Previous input' }));
		await vi.waitFor(() => expect(page.url.searchParams.get('input')).toBe('regenerators-books'));
		expect(screen.getByLabelText('Name:')).toHaveValue('Alex');
		await fireEvent.input(screen.getByRole('textbox', { name: /take on this book/ }), {
			target: { value: 'My take' }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		expect(mock.submitted).toHaveBeenLastCalledWith(
			expect.objectContaining({
				confidential: 'Alex',
				content: JSON.stringify({ bookdid: 'selvbestemmelsesteorien', comment: 'My take' })
			}),
			'books-question'
		);
		expect(
			mock.configurations.find((configuration) => configuration.submitOnly)
		).not.toHaveProperty('snapshot');
		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: '' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(screen.getByLabelText('Name:')).toHaveValue('');
	});

	test('anonymous choice stops prompting and can be changed from the user icon', async () => {
		renderInputs();
		expect(screen.queryByRole('checkbox', { name: 'Anonymous' })).not.toBeInTheDocument();
		expect(screen.getByLabelText('Name:')).toHaveValue('');
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(mock.submitted).not.toHaveBeenCalled();
		await fireEvent.input(screen.getByRole('textbox', { name: /Type your inputs here/ }), {
			target: { value: 'Anonymous comment' }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		expect(mock.submitted).toHaveBeenLastCalledWith(
			expect.objectContaining({ confidential: 'Anonymous' }),
			'comments-question'
		);
		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: 'Sam' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(screen.getByLabelText('Name:')).toHaveValue('Sam');
	});

	test.each(['names', 'places', 'books', 'comments', 'declaration'])(
		'opens comments manually during the %s step and cancels without submitting or navigating',
		async (step) => {
			page.url.searchParams.set('input', `regenerators-${step}`);
			renderInputs(`regenerators-presentation-state-${step}`);
			await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
			const originalUrl = page.url.href;
			expect(screen.getByRole('main')).toBeInTheDocument();
			expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();

			await fireEvent.click(
				screen.getByRole('button', { name: 'Ask a question or leave a comment' })
			);
			expect(screen.queryByRole('main')).not.toBeInTheDocument();
			const commentInput = screen.getByRole('textbox', { name: /Type your inputs here/ });
			await fireEvent.input(commentInput, { target: { value: 'My draft question' } });
			expect(screen.getByRole('button', { name: 'Cancel' })).toHaveAttribute('type', 'button');
			await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

			expect(screen.getByRole('main')).toBeInTheDocument();
			expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
			expect(mock.submitted).not.toHaveBeenCalled();
			expect(page.url.href).toBe(originalUrl);
			await fireEvent.click(
				screen.getByRole('button', { name: 'Ask a question or leave a comment' })
			);
			expect(screen.getByRole('textbox', { name: /Type your inputs here/ })).toHaveValue(
				'My draft question'
			);
			await fireEvent.click(
				screen.getByRole('button', { name: 'Ask a question or leave a comment' })
			);
			expect(screen.getByRole('main')).toBeInTheDocument();
			expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
		}
	);

	test('submits a manual question before the comments step using the participant name', async () => {
		page.url.searchParams.set('input', 'regenerators-books');
		renderInputs('regenerators-presentation-state-books');
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: 'Alex' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		mock.submitted.mockClear();
		await fireEvent.click(
			screen.getByRole('button', { name: 'Ask a question or leave a comment' })
		);
		expect(screen.getByLabelText('Name:')).toHaveValue('Alex');
		expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
		await fireEvent.input(screen.getByRole('textbox', { name: /Type your inputs here/ }), {
			target: { value: 'My early question' }
		});
		await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
		expect(mock.submitted).toHaveBeenCalledExactlyOnceWith(
			expect.objectContaining({
				content: JSON.stringify({ votes: 0, comment: 'My early question' }),
				confidential: 'Alex'
			}),
			'comments-question'
		);
		expect(screen.getByRole('textbox', { name: /Type your inputs here/ })).toHaveValue('');
		expect(screen.getByRole('status')).toHaveTextContent('Sending...');
		await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(screen.getByRole('textbox', { name: /take on this book/ })).toBeInTheDocument();
		expect(page.url.searchParams.get('input')).toBe('regenerators-books');
	});

	test('the initial and reopened name forms take precedence over manual comments', async () => {
		page.url.searchParams.set('input', 'regenerators-names');
		renderInputs('regenerators-presentation-state-names');
		await fireEvent.click(
			screen.getByRole('button', { name: 'Ask a question or leave a comment' })
		);
		expect(screen.getByRole('button', { name: 'Continue' })).toBeInTheDocument();
		expect(
			screen.queryByRole('textbox', { name: /Type your inputs here/ })
		).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		await fireEvent.input(screen.getByRole('textbox', { name: /Type your inputs here/ }), {
			target: { value: 'My draft question' }
		});

		await fireEvent.click(screen.getByRole('button', { name: 'Change your name' }));
		expect(screen.getByRole('button', { name: 'Continue' })).toBeInTheDocument();
		expect(
			screen.queryByRole('textbox', { name: /Type your inputs here/ })
		).not.toBeInTheDocument();
		expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
		await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: 'Sam' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(screen.getByLabelText('Name:')).toHaveValue('Sam');
		expect(screen.getByRole('textbox', { name: /Type your inputs here/ })).toHaveValue(
			'My draft question'
		);
		expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(screen.getByText('Welcome Sam')).toBeInTheDocument();
	});

	test('manual comments stay open during live state changes and cancel returns to the current step', async () => {
		page.url.searchParams.set('input', 'regenerators-names');
		renderInputs('regenerators-presentation-state-names');
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		await fireEvent.click(
			screen.getByRole('button', { name: 'Ask a question or leave a comment' })
		);
		await fireEvent.input(screen.getByRole('textbox', { name: /Type your inputs here/ }), {
			target: { value: 'My draft question' }
		});
		mock.state!.entities = [
			{ ...mock.state!.entities[0], question: 'regenerators-presentation-state-comments' }
		];
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-comments')
		);
		expect(screen.getByRole('textbox', { name: /Type your inputs here/ })).toHaveValue(
			'My draft question'
		);
		expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
		await fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(screen.getByRole('main')).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: /Type your inputs here/ })).toHaveValue(
			'My draft question'
		);
		expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument();
		expect(mock.submitted).not.toHaveBeenCalled();
	});

	test.each([false, true])(
		'renders comment history and live updates when manually opened is %s',
		async (manuallyOpened) => {
			const comment: MessageExtended = {
				id: 'existing-comment',
				content: JSON.stringify({ votes: 2, comment: 'An existing question' }),
				confidential: 'Alex',
				language: 'en',
				creation_date: new Date('2026-10-27T12:00:00Z')
			};
			renderInputs('regenerators-presentation-state-comments', [comment]);
			expect(mock.configurations).toContainEqual(
				expect.objectContaining({
					snapshot: { entities: [comment], cursor: 43 }
				})
			);
			expect(mock.createSortedSelection).toHaveBeenCalledWith(
				'sortedCommentsAnswers',
				'creation_date',
				false
			);
			expect(screen.queryByText('An existing question')).not.toBeInTheDocument();
			await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
			if (manuallyOpened) {
				await fireEvent.click(
					screen.getByRole('button', { name: 'Ask a question or leave a comment' })
				);
			}
			expect(mock.getSelectedEntities).toHaveBeenCalledWith('sortedCommentsAnswers');
			expect(screen.getByText('An existing question')).toBeInTheDocument();
			expect(screen.getByLabelText('2 votes')).toBeInTheDocument();
			expect(screen.getByText('Alex:')).toBeInTheDocument();
			expect(
				screen.queryByText(
					comment.creation_date!.toLocaleString(undefined, {
						dateStyle: 'short',
						timeStyle: 'short'
					})
				)
			).not.toBeInTheDocument();

			mock.comments!.entities = [
				{
					id: 'live-comment',
					content: JSON.stringify({ votes: 0, comment: 'A new anonymous question' }),
					language: 'en'
				},
				{ ...comment, content: JSON.stringify({ votes: 3, comment: 'An updated question' }) }
			];
			expect(await screen.findByText('A new anonymous question')).toBeInTheDocument();
			expect(screen.getByText('Anonymous:')).toBeInTheDocument();
			expect(screen.getByText('An updated question')).toBeInTheDocument();
			expect(screen.getByLabelText('3 votes')).toBeInTheDocument();
			expect(screen.queryByText('An existing question')).not.toBeInTheDocument();
			expect(mock.submitted).not.toHaveBeenCalled();
			await fireEvent.click(screen.getAllByRole('button', { name: '+1' })[1]);
			expect(mock.submitted).toHaveBeenLastCalledWith(
				expect.objectContaining({
					id: comment.id,
					content: JSON.stringify({ votes: 4, comment: 'An updated question' }),
					confidential: 'Alex'
				}),
				'comments-question'
			);
			mock.comments!.entities = [
				{
					...comment,
					content: JSON.stringify({ votes: 4, comment: 'An updated question' })
				}
			];
			await screen.findByLabelText('4 votes');
			await fireEvent.click(screen.getByRole('button', { name: '-1' }));
			expect(mock.submitted).toHaveBeenLastCalledWith(
				expect.objectContaining({
					id: comment.id,
					content: JSON.stringify({ votes: 3, comment: 'An updated question' })
				}),
				'comments-question'
			);
		}
	);

	test('live state changes update the query while preserving other parameters', async () => {
		renderInputs();
		await vi.waitFor(() => expect(mock.state).toBeDefined());
		mock.state!.entities = [
			{ ...mock.state!.entities[0], question: 'regenerators-presentation-state-books' }
		];
		await vi.waitFor(() => expect(page.url.searchParams.get('input')).toBe('regenerators-books'));
		expect(page.url.searchParams.get('debug')).toBe('true');
		expect(goto).toHaveBeenCalledWith(expect.any(URL), {
			replaceState: true,
			noScroll: true,
			keepFocus: true
		});
		expect(screen.getByText('Book', { selector: '.title' })).toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Next input' })).toBeDisabled();
		mock.state!.entities = [
			{ ...mock.state!.entities[0], question: 'regenerators-presentation-state-comments' }
		];
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-comments')
		);
		expect(screen.getByRole('button', { name: 'Next input' })).toBeDisabled();
		await fireEvent.click(screen.getByRole('button', { name: 'Next input' }));
		expect(page.url.searchParams.get('input')).toBe('regenerators-comments');
	});

	test('follows declaration state changes, supports navigation back, and locks it when the presenter returns to comments', async () => {
		renderInputs();
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		mock.state!.entities = [
			{ ...mock.state!.entities[0], question: 'regenerators-presentation-state-declaration' }
		];
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-declaration')
		);
		expect(page.url.searchParams.get('debug')).toBe('true');
		expect(screen.getByText('Our Reading of the Declaration:')).toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Next input' })).toBeDisabled();
		await fireEvent.click(screen.getByRole('button', { name: 'Previous input' }));
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-comments')
		);
		expect(screen.getByRole('button', { name: 'Next input' })).toBeEnabled();
		await fireEvent.click(screen.getByRole('button', { name: 'Next input' }));
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-declaration')
		);
		mock.state!.entities = [
			{ ...mock.state!.entities[0], question: 'regenerators-presentation-state-comments' }
		];
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-comments')
		);
		expect(screen.queryByText('Our Reading of the Declaration:')).not.toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Next input' })).toBeDisabled();
	});

	test.each(['Alex', ''])(
		'selects and releases declaration paragraphs as participant %j',
		async (name) => {
			const paragraph = {
				id: 'paragraph',
				content: 'Education belongs to everyone.',
				confidential: '',
				language: 'en'
			} as MessageExtended;
			page.url.searchParams.set('input', 'regenerators-declaration');
			renderInputs('regenerators-presentation-state-declaration', [], [paragraph]);
			await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: name } });
			await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
			mock.submitted.mockClear();
			const [selected, available] = within(screen.getByRole('main')).getAllByRole('list');
			expect(within(available).getByText(paragraph.content)).toBeInTheDocument();
			expect(screen.queryByRole('button', { name: '+1' })).not.toBeInTheDocument();
			await fireEvent.click(within(available).getByRole('button', { name: paragraph.content }));
			expect(mock.submitted).toHaveBeenCalledExactlyOnceWith(
				expect.objectContaining({
					id: paragraph.id,
					content: paragraph.content,
					confidential: name || 'Anonymous'
				}),
				undefined
			);
			mock.declaration!.entities = [{ ...paragraph, confidential: name || 'Anonymous' }];
			await vi.waitFor(() =>
				expect(within(selected).getByText(`${name || 'Anonymous'}:`)).toBeInTheDocument()
			);
			expect(within(selected).getByText(paragraph.content)).toBeInTheDocument();
			expect(within(available).queryByText(paragraph.content)).not.toBeInTheDocument();
			await fireEvent.click(
				within(selected).getByRole('button', { name: new RegExp(paragraph.content) })
			);
			expect(mock.submitted).toHaveBeenLastCalledWith(
				expect.objectContaining({ id: paragraph.id, content: paragraph.content, confidential: '' }),
				undefined
			);
			mock.declaration!.entities = [{ ...paragraph, confidential: '' }];
			await vi.waitFor(() =>
				expect(within(available).getByText(paragraph.content)).toBeInTheDocument()
			);
			expect(within(selected).queryByText(paragraph.content)).not.toBeInTheDocument();
		}
	);

	test('shows new left-column entries until that list is scrolled and lets the arrow scroll down', async () => {
		const initial = {
			id: 'initial',
			content: 'Initial paragraph',
			confidential: 'Sam'
		} as MessageExtended;
		const added = {
			id: 'added',
			content: 'New paragraph',
			confidential: 'Alex'
		} as MessageExtended;
		page.url.searchParams.set('input', 'regenerators-declaration');
		renderInputs('regenerators-presentation-state-declaration', [], [initial]);
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		const [selected, available] = within(screen.getByRole('main')).getAllByRole('list');
		expect(
			screen.queryByRole('button', { name: 'Scroll to new declaration entries' })
		).not.toBeInTheDocument();

		mock.declaration!.entities = [initial, added];
		const arrow = await screen.findByRole('button', { name: 'Scroll to new declaration entries' });
		await fireEvent.scroll(available);
		expect(arrow).toBeInTheDocument();
		await fireEvent.scroll(selected);
		await vi.waitFor(() => expect(arrow).not.toBeInTheDocument());

		mock.declaration!.entities = [{ ...initial, confidential: 'Jo' }, added];
		await vi.waitFor(() => expect(within(selected).getByText('Jo:')).toBeInTheDocument());
		expect(
			screen.queryByRole('button', { name: 'Scroll to new declaration entries' })
		).not.toBeInTheDocument();

		const scrollTo = vi.fn();
		selected.scrollTo = scrollTo;
		Object.defineProperty(selected, 'scrollHeight', { configurable: true, value: 800 });
		mock.declaration!.entities = [
			initial,
			added,
			{ ...added, id: 'latest', content: 'Latest paragraph' }
		];
		await fireEvent.click(
			await screen.findByRole('button', { name: 'Scroll to new declaration entries' })
		);
		expect(scrollTo).toHaveBeenCalledWith({ top: 800, behavior: 'smooth' });
		await vi.waitFor(() =>
			expect(
				screen.queryByRole('button', { name: 'Scroll to new declaration entries' })
			).not.toBeInTheDocument()
		);
	});

	test('hydrates declaration paragraphs, receives live selections, and disconnects on unmount', async () => {
		const paragraph = {
			id: 'paragraph',
			content: 'A shared declaration.',
			language: 'en',
			confidential: 'Sam'
		} as MessageExtended;
		page.url.searchParams.set('input', 'regenerators-declaration');
		const { unmount } = renderInputs(
			'regenerators-presentation-state-declaration',
			[],
			[paragraph]
		);
		await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
		expect(mock.configurations).toContainEqual(
			expect.objectContaining({ snapshot: { entities: [paragraph], cursor: 44 } })
		);
		expect(mock.createSortedSelection).toHaveBeenCalledWith(
			'sortedDeclarationAnswers',
			'last_modified_date',
			true
		);
		const [selected, available] = within(screen.getByRole('main')).getAllByRole('list');
		expect(within(selected).getByText('Sam:')).toBeInTheDocument();
		mock.declaration!.entities = [{ ...paragraph, confidential: '' }];
		await vi.waitFor(() =>
			expect(within(available).getByText(paragraph.content)).toBeInTheDocument()
		);
		expect(within(selected).queryByText(paragraph.content)).not.toBeInTheDocument();
		expect(mock.submitted).not.toHaveBeenCalled();
		const disconnect = mock.declaration!.client.disconnect;
		unmount();
		expect(disconnect).toHaveBeenCalledOnce();
	});

	test.each(['Alex', ''])(
		'submits declaration comments as plain text with participant %j',
		async (name) => {
			page.url.searchParams.set('input', 'regenerators-declaration');
			renderInputs('regenerators-presentation-state-declaration');
			await fireEvent.input(screen.getByLabelText('Name:'), { target: { value: name } });
			await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
			mock.submitted.mockClear();
			const textarea = screen.getByRole('textbox', {
				name: 'I can no longer accept a narrative ...'
			});
			expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
			await fireEvent.input(textarea, { target: { value: '   ' } });
			expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
			await fireEvent.input(textarea, { target: { value: 'that excludes our voices.' } });
			await fireEvent.click(screen.getByRole('button', { name: 'Send' }));
			expect(mock.submitted).toHaveBeenCalledExactlyOnceWith(
				expect.objectContaining({
					content: 'I can no longer accept a narrative that excludes our voices.',
					confidential: name || 'Anonymous'
				}),
				'declaration-question'
			);
			expect(textarea).toHaveValue('');
			expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
		}
	);

	test('replaces an obsolete link selection with the current input and keeps the footer link', async () => {
		page.url.searchParams.set('input', 'link');
		renderInputs();
		await vi.waitFor(() =>
			expect(page.url.searchParams.get('input')).toBe('regenerators-comments')
		);
		expect(screen.getByRole('link', { name: /Presentation/ })).toHaveAttribute(
			'href',
			'/presentation/test'
		);
	});
});
