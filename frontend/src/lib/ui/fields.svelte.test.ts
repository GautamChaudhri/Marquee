import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Harness from './FieldHarness.test.svelte';
import Select from './Select.svelte';
import SearchField from './SearchField.svelte';
import TextField from './TextField.svelte';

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
