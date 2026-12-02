import { describe, expect, test } from 'vitest';

import { currentInput, getInputsUrl, inputEnabled, selectedInput } from './inputs';

describe('Mobile input state', () => {
	test.each([
		[
			'https://example.org/presentation/deck',
			'regenerators-names',
			'https://example.org/presentation/deck/inputs?input=regenerators-names'
		],
		[
			'https://example.org/presentation/deck/qrcode?input=regenerators-places',
			'regenerators-places',
			'https://example.org/presentation/deck/inputs?input=regenerators-places'
		],
		[
			'https://example.org/presentation/deck/inputs/',
			'regenerators-comments',
			'https://example.org/presentation/deck/inputs?input=regenerators-comments'
		],
		[
			'https://example.org/presentation/deck#declaration',
			'regenerators-declaration',
			'https://example.org/presentation/deck/inputs?input=regenerators-declaration'
		],
		[
			'https://example.org/presentation/deck/qrcode/?input=regenerators-books',
			null,
			'https://example.org/presentation/deck/inputs'
		]
	])('builds canonical inputs URLs from %s', (currentUrl, input, expected) => {
		expect(getInputsUrl(new URL(currentUrl), input)).toBe(expected);
	});

	test('reads the state question without accepting unrelated question names', () => {
		expect(currentInput('regenerators-presentation-state-names')).toBe('regenerators-names');
		expect(currentInput('regenerators-presentation-state-places')).toBe('regenerators-places');
		expect(currentInput('regenerators-presentation-state-books')).toBe('regenerators-books');
		expect(currentInput('regenerators-presentation-state-comments')).toBe('regenerators-comments');
		expect(currentInput('regenerators-presentation-state-declaration')).toBe(
			'regenerators-declaration'
		);
		expect(currentInput('regenerators-declaration')).toBeUndefined();
		expect(currentInput('regenerators-books')).toBeUndefined();
		expect(currentInput('regenerators-presentation-state-unknown')).toBeUndefined();
	});

	test('enables only current and preceding inputs, including when state moves backwards', () => {
		expect(inputEnabled('regenerators-names', 'regenerators-names')).toBe(true);
		expect(inputEnabled('regenerators-places', 'regenerators-names')).toBe(false);
		expect(inputEnabled('regenerators-names', 'regenerators-places')).toBe(true);
		expect(inputEnabled('regenerators-places', 'regenerators-books')).toBe(true);
		expect(inputEnabled('regenerators-books', 'regenerators-books')).toBe(true);
		expect(inputEnabled('regenerators-comments', 'regenerators-books')).toBe(false);
		expect(inputEnabled('regenerators-books', 'regenerators-places')).toBe(false);
		expect(inputEnabled('regenerators-declaration', 'regenerators-comments')).toBe(false);
		expect(inputEnabled('regenerators-declaration', 'regenerators-declaration')).toBe(true);
		expect(inputEnabled('regenerators-comments', 'regenerators-declaration')).toBe(true);
		expect(inputEnabled('regenerators-places')).toBe(false);
		expect(inputEnabled('link')).toBe(false);
		expect(inputEnabled('link', 'regenerators-comments')).toBe(false);
		expect(inputEnabled('unknown', 'regenerators-comments')).toBe(false);
	});

	test('honors unlocked deep links and falls back to the presenter for locked or invalid links', () => {
		expect(selectedInput('regenerators-names', 'regenerators-comments')).toBe('regenerators-names');
		expect(selectedInput('regenerators-places', 'regenerators-comments')).toBe(
			'regenerators-places'
		);
		expect(selectedInput('regenerators-comments', 'regenerators-places')).toBe(
			'regenerators-places'
		);
		expect(selectedInput('unknown', 'regenerators-books')).toBe('regenerators-books');
		expect(selectedInput(null, 'regenerators-books')).toBe('regenerators-books');
		expect(selectedInput('regenerators-declaration', 'regenerators-declaration')).toBe(
			'regenerators-declaration'
		);
		expect(selectedInput('regenerators-declaration', 'regenerators-comments')).toBe(
			'regenerators-comments'
		);
		expect(selectedInput('regenerators-comments', 'regenerators-declaration')).toBe(
			'regenerators-comments'
		);
		expect(selectedInput(null, 'regenerators-declaration')).toBe('regenerators-declaration');
		expect(selectedInput(null)).toBeUndefined();
		expect(selectedInput('link')).toBeUndefined();
		expect(selectedInput('link', 'regenerators-comments')).toBe('regenerators-comments');
	});
});
