import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import TableDemo from './TableDemo.svelte';

vi.mock('svelte/transition', async (importOriginal) => ({
	...(await importOriginal<typeof import('svelte/transition')>()),
	fade: () => ({ duration: 0 })
}));

beforeEach(() => {
	Object.defineProperty(Element.prototype, 'getAnimations', {
		configurable: true,
		value: () => []
	});
});

afterEach(() => {
	Reflect.deleteProperty(Element.prototype, 'getAnimations');
});

it('shows five workshops and filters to three without changing the selected rows', async () => {
	render(TableDemo);
	const [, bodyRows] = within(screen.getByRole('table')).getAllByRole('rowgroup');
	const body = within(bodyRows);
	const filter = screen.getByRole('checkbox', { name: 'Show available workshops only' });
	expect(body.getAllByRole('row')).toHaveLength(5);

	const fullWorkshop = body.getByRole('row', { name: /Prototyping/ });
	await fireEvent.click(within(fullWorkshop).getByRole('checkbox'));
	await fireEvent.click(filter);
	expect(body.getAllByRole('row')).toHaveLength(3);
	expect(body.queryByText('Full')).not.toBeInTheDocument();

	await fireEvent.click(filter);
	expect(body.getAllByRole('row')).toHaveLength(5);
	expect(
		within(body.getByRole('row', { name: /Prototyping/ })).getByRole('checkbox')
	).toBeChecked();
});

it('shows the custom header menu and can hide and restore all table selection boxes', async () => {
	render(TableDemo);
	const table = within(screen.getByRole('table'));
	await fireEvent.click(
		table.getByRole('button', { name: 'Toggle Menu in table header with more options' })
	);
	expect(table.getByText('Showing 5 of 5 workshops · 0 selected')).toBeInTheDocument();
	expect(table.getAllByRole('checkbox')).toHaveLength(6);

	const toggle = screen.getByRole('checkbox', { name: 'Show row selection boxes' });
	await fireEvent.click(toggle);
	expect(table.queryByRole('checkbox')).not.toBeInTheDocument();
	expect(table.getAllByRole('cell')).toHaveLength(30);

	await fireEvent.click(toggle);
	expect(table.getAllByRole('checkbox')).toHaveLength(6);
});

it('counts each workshop once when selecting all after selecting a row', async () => {
	render(TableDemo);
	const table = within(screen.getByRole('table'));
	const [header, body] = table.getAllByRole('rowgroup');
	const rowCheckbox = within(within(body).getByRole('row', { name: /Sketching/ })).getByRole(
		'checkbox'
	);
	await fireEvent.click(rowCheckbox);
	await fireEvent.click(
		table.getByRole('button', { name: 'Toggle Menu in table header with more options' })
	);
	expect(table.getByText('Showing 5 of 5 workshops · 1 selected')).toBeInTheDocument();

	await fireEvent.click(within(header).getByRole('checkbox'));
	expect(table.getByText('Showing 5 of 5 workshops · 5 selected')).toBeInTheDocument();
	expect(within(body).getAllByRole('checkbox', { checked: true })).toHaveLength(5);
});
