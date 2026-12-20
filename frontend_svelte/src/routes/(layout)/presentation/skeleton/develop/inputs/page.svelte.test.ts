import '@testing-library/jest-dom/vitest';
import 'flyonui/flyonui';

import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { expect, test, vi } from 'vitest';

import Page from './+page.svelte';
import type { PageData } from './$types';

vi.mock('$app/state', () => ({ page: { data: {}, url: new URL('https://example.org/inputs') } }));
vi.mock('$app/forms', () => ({ enhance: vi.fn() }));

test('shows both copyable arrays by default and filters them independently of the import category', async () => {
	const existing = {
		book: [
			{ title: 'A "book"', author: 'Author', link: 'https://example.org', image: '', alt: '' }
		],
		spotify: ['https://open.spotify.com/embed/episode/example?si=share']
	};
	render(Page, {
		data: {
			presentationUrl: '/presentation/skeleton/develop',
			literatureText: { id: 'literature' },
			microsoftSession: true,
			existing,
			invalid: { book: 0, spotify: 0 }
		} as PageData,
		form: null
	});

	const accordion = screen.getByRole('button', { name: 'Existing' });
	const bookFilter = screen.getByRole('checkbox', { name: 'Book' });
	const spotifyFilter = screen.getByRole('checkbox', { name: 'Spotify' });
	expect(accordion).toHaveAttribute('aria-expanded', 'false');
	expect(bookFilter).toBeChecked();
	expect(spotifyFilter).toBeChecked();

	await fireEvent.click(accordion);
	await waitFor(() => expect(accordion).toHaveAttribute('aria-expanded', 'true'));
	expect(screen.getByLabelText('Book entries')).toHaveValue(JSON.stringify(existing.book, null, 2));
	expect(screen.getByLabelText('Spotify entries')).toHaveValue(
		JSON.stringify(existing.spotify, null, 2)
	);

	await fireEvent.click(bookFilter);
	expect(accordion).toHaveAttribute('aria-expanded', 'true');
	expect(screen.queryByLabelText('Book entries')).not.toBeInTheDocument();
	expect(screen.getByLabelText('Spotify entries')).toBeVisible();
	expect(screen.getByLabelText('Category')).toHaveValue('book');

	await fireEvent.click(spotifyFilter);
	expect(screen.queryByLabelText('Spotify entries')).not.toBeInTheDocument();
	await fireEvent.click(bookFilter);
	expect(screen.getByLabelText('Book entries')).toBeVisible();
});
