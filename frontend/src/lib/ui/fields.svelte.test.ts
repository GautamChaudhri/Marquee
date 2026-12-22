import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Field from './Field.svelte';
import Harness from './FieldHarness.test.svelte';
import Pairs from './FieldPairs.test.svelte';
import Row from './Row.svelte';
import Select from './Select.svelte';
import SearchField from './SearchField.svelte';
import TextField from './TextField.svelte';
import { markup } from './testing.ts';

const values = () => JSON.parse(screen.getByTestId('values').textContent!);

describe('Field', () => {
	it('names the control inside it, whichever it is', () => {
		render(Harness);
		expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('Alien');
		expect(screen.getByRole('spinbutton', { name: 'Limit' })).toHaveValue(300);
		expect(screen.getByRole('combobox', { name: 'Sort' })).toHaveAttribute('id', 'sort');
		expect(screen.getByRole('textbox', { name: 'Own control' })).toBeInTheDocument();
		expect(screen.getByRole('spinbutton', { name: 'Port' })).toHaveAttribute('id', 'port');
	});

	it('gives the control its note and its error, and marks it refused', async () => {
		const { rerender } = render(Harness, { note: 'Unit: seconds' });
		for (const control of [
			screen.getByRole('textbox', { name: 'Title' }),
			screen.getByRole('spinbutton', { name: 'Port' })
		]) {
			expect(control).toHaveAccessibleDescription('Unit: seconds');
			expect(control).not.toHaveAttribute('aria-invalid');
		}
		await rerender({ error: 'From 1 to 600.' });
		expect(screen.getAllByRole('alert')).toHaveLength(2);
		for (const control of [
			screen.getByRole('textbox', { name: 'Title' }),
			screen.getByRole('spinbutton', { name: 'Port' })
		]) {
			expect(control).toHaveAccessibleDescription('Unit: seconds From 1 to 600.');
			expect(control).toHaveAttribute('aria-invalid', 'true');
		}
		expect(screen.getByRole('spinbutton', { name: 'Limit' })).not.toHaveAttribute('aria-invalid');
	});
});

describe('A control and its label', () => {
	const ids = () => [...document.querySelectorAll('[id]')].map((el) => el.id);

	it('gives the id to the first control only, and the label with it', async () => {
		render(Pairs);
		expect(new Set(ids()).size).toBe(ids().length);
		for (const label of ['Two in a field', 'Two in a row']) {
			await userEvent.click(screen.getByText(label));
			expect(screen.getByRole('textbox', { name: label })).toHaveFocus();
		}
		expect(screen.getByRole('combobox', { name: 'Sort, field' })).toBeInTheDocument();
		expect(screen.getByRole('combobox', { name: 'Sort, row' })).toBeInTheDocument();
	});

	it('names a control in a row that gives it no id', () => {
		render(Pairs);
		expect(screen.getByRole('textbox', { name: 'Row label' })).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: 'Own name' })).toBeInTheDocument();
		expect(screen.queryByRole('textbox', { name: 'Not this' })).toBeNull();
	});

	it('points the label at a control that has an id of its own', async () => {
		render(Pairs);
		await userEvent.click(screen.getByText('Own id'));
		expect(screen.getByRole('textbox', { name: 'Own id' })).toHaveFocus();
		expect(screen.getByRole('textbox', { name: 'Own id' })).toHaveAttribute('id', 'mine');
	});

	it('hands the label over when one control takes the place of another', async () => {
		const { rerender } = render(Pairs);
		await rerender({ swapped: true });
		expect(screen.getByRole('combobox', { name: 'Swapped' })).toHaveAttribute('id');
		await rerender({ swapped: false });
		expect(screen.getByRole('textbox', { name: 'Swapped' })).toHaveAttribute('id');
		expect(new Set(ids()).size).toBe(ids().length);
	});

	it("adds a caller's description to the field's, and takes its `aria-invalid`", () => {
		render(Pairs);
		for (const role of ['textbox', 'combobox']) {
			const control = screen.getByRole(role, { name: `Described ${role}` });
			expect(control).toHaveAccessibleDescription('Unit: seconds Up to 600');
			expect(control).toHaveAttribute('aria-invalid', 'true');
		}
	});
});

describe('TextField', () => {
	it('binds words, and a number as a number', async () => {
		render(Harness);
		const title = screen.getByRole('textbox', { name: 'Title' });
		await userEvent.clear(title);
		await userEvent.type(title, 'Heat');
		const limit = screen.getByRole('spinbutton', { name: 'Limit' });
		await userEvent.clear(limit);
		expect(values()).toMatchObject({ title: 'Heat', limit: null });
		await userEvent.type(limit, '45');
		expect(values().limit).toBe(45);
	});

	it.each(['text', 'password', 'url', 'number'] as const)('takes the %s type', (type) => {
		const { container } = render(TextField, { type, 'aria-label': 'Key', mono: true, size: 'lg' });
		const input = container.querySelector('input')!;
		expect(input.type).toBe(type);
		expect(input).toHaveClass('control', 'lg', 'mono');
	});

	it('can be refused or disabled without a Field around it', () => {
		render(TextField, { 'aria-label': 'Key', invalid: true, disabled: true });
		expect(screen.getByRole('textbox', { name: 'Key' })).toBeDisabled();
		expect(screen.getByRole('textbox', { name: 'Key' })).toHaveAttribute('aria-invalid', 'true');
	});
});

describe('Select', () => {
	it('binds the choice, and tells of it once it has changed', async () => {
		const onsort = vi.fn();
		render(Harness, { onsort });
		expect(onsort).not.toHaveBeenCalled();
		await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Sort' }), 'Year');
		expect(onsort).toHaveBeenCalledExactlyOnceWith('year');
		expect(values().sort).toBe('year');
	});

	it('says nothing when it opens without a value', () => {
		const onchange = vi.fn();
		render(Select, { 'aria-label': 'Sort', options: [{ value: 'a', label: 'A' }], onchange });
		expect(screen.getByRole('combobox')).toHaveValue('a');
		expect(onchange).not.toHaveBeenCalled();
	});
});

describe('Select without a value', () => {
	it('tells of the first choice, also when its options come late', async () => {
		const onchange = vi.fn();
		const { rerender } = render(Select, { 'aria-label': 'Sort', options: [], onchange });
		await rerender({
			options: [
				{ value: 'a', label: 'A' },
				{ value: 'b', label: 'B' }
			]
		});
		expect(onchange).not.toHaveBeenCalled();
		await userEvent.selectOptions(screen.getByRole('combobox'), 'B');
		expect(onchange).toHaveBeenCalledExactlyOnceWith('b');
	});
});

describe('SearchField', () => {
	it('is a search box named by its label, which is its placeholder too', async () => {
		render(Harness);
		const search = screen.getByRole('searchbox', { name: 'Search titles' });
		expect(search).toHaveAttribute('placeholder', 'Search titles');
		await userEvent.type(search, 'ali');
		expect(values().search).toBe('ali');
	});

	it('can say something else in its placeholder', () => {
		render(SearchField, { label: 'Search titles', placeholder: 'Title or year', disabled: true });
		const search = screen.getByRole('searchbox', { name: 'Search titles' });
		expect(search).toHaveAttribute('placeholder', 'Title or year');
		expect(search).toBeDisabled();
	});
});

describe('A field with more than words beneath it', () => {
	it('takes a snippet as its note; the note and the error each have a test id', () => {
		render(Field, {
			label: 'Bypass',
			for: 'bypass',
			note: markup('<span>Format: <code>*.example.org</code></span>'),
			noteTestid: 'format',
			error: 'Host name required.',
			errorTestid: 'refused',
			children: markup('<input id="bypass" aria-describedby="bypass-note bypass-error">')
		});
		expect(screen.getByTestId('format').querySelector('code')).toHaveTextContent('*.example.org');
		expect(screen.getByRole('alert')).toBe(screen.getByTestId('refused'));
		expect(screen.getByRole('textbox', { name: 'Bypass' })).toHaveAccessibleDescription(
			'Format: *.example.org Host name required.'
		);
	});
});

describe('A row with more than words beneath it', () => {
	it('takes a snippet as its note and as its error, each with a test id', () => {
		render(Row, {
			label: 'Bypass',
			note: markup('<span>Format: <code>*.example.org</code></span>'),
			noteTestid: 'format',
			error: markup('<span>Host name required after <code>*.</code></span>'),
			errorTestid: 'refused'
		});
		expect(screen.getByTestId('format').querySelector('code')).toHaveTextContent('*.example.org');
		expect(screen.getByTestId('refused')).toHaveTextContent('Host name required after *.');
		expect(screen.getByRole('alert')).toBe(screen.getByTestId('refused'));
	});
});
