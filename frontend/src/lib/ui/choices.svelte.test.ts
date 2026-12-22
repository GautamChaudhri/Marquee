import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Checkbox from './Checkbox.svelte';
import Chip from './Chip.svelte';
import ListButton from './ListButton.svelte';
import Segmented from './Segmented.svelte';
import Switch from './Switch.svelte';
import SwitchRows from './SwitchRows.test.svelte';
import Tabs from './Tabs.svelte';
import Tag from './Tag.svelte';
import { markup, words } from './testing.ts';

describe('Tabs', () => {
	const tabs = [
		{ key: 'ranked', label: 'Ranked', count: 3 },
		{ key: 'closed', label: 'Closed', disabled: true },
		{ key: 'rejected', label: 'Rejected' }
	];
	const props = { tabs, active: 'ranked', label: 'Posters', idPrefix: 'run', onChange: vi.fn() };

	it('is a tab list whose tabs name their panels', () => {
		render(Tabs, props);
		expect(screen.getByRole('tablist', { name: 'Posters' })).toBeInTheDocument();
		const on = screen.getByRole('tab', { name: 'Ranked 3' });
		expect(on).toHaveAttribute('aria-selected', 'true');
		expect(on).toHaveAttribute('id', 'run-tab-ranked');
		expect(on).toHaveAttribute('aria-controls', 'run-panel-ranked');
		expect(on).toHaveAttribute('tabindex', '0');
		expect(screen.getByRole('tab', { name: 'Rejected' })).toHaveAttribute('tabindex', '-1');
	});

	it('moves with the arrow keys, Home, and End, past a disabled tab', async () => {
		const onChange = vi.fn();
		const { rerender } = render(Tabs, { ...props, onChange });
		screen.getByRole('tab', { name: 'Ranked 3' }).focus();
		await userEvent.keyboard('{ArrowRight}');
		expect(onChange).toHaveBeenLastCalledWith('rejected');
		expect(screen.getByRole('tab', { name: 'Rejected' })).toHaveFocus();
		await rerender({ active: 'rejected' });
		await userEvent.keyboard('{ArrowRight}');
		expect(onChange).toHaveBeenLastCalledWith('ranked');
		await userEvent.keyboard('{End}');
		expect(onChange).toHaveBeenLastCalledWith('rejected');
		await userEvent.keyboard('{Home}');
		expect(onChange).toHaveBeenLastCalledWith('ranked');
		await userEvent.keyboard('{ArrowLeft}');
		expect(onChange).toHaveBeenLastCalledWith('rejected');
	});

	it('can be reached by keyboard while the open tab is disabled', async () => {
		const onChange = vi.fn();
		render(Tabs, { ...props, active: 'closed', onChange });
		expect(screen.getByRole('tab', { name: 'Closed' })).toHaveAttribute('tabindex', '-1');
		await userEvent.tab();
		expect(screen.getByRole('tab', { name: 'Ranked 3' })).toHaveFocus();
		await userEvent.keyboard('{ArrowRight}');
		expect(onChange).toHaveBeenLastCalledWith('rejected');
	});

	it('does not open a disabled tab', async () => {
		const onChange = vi.fn();
		render(Tabs, { ...props, onChange });
		const closed = screen.getByRole('tab', { name: 'Closed' });
		expect(closed).toBeDisabled();
		await userEvent.click(closed);
		expect(onChange).not.toHaveBeenCalled();
	});
});

describe('Segmented', () => {
	const options = [
		{ value: 'list', label: 'List', icon: 'list', count: 4 },
		{ value: 'gallery', label: 'Gallery' }
	];

	it('is a radio group moved through with the arrow keys', async () => {
		const onchange = vi.fn();
		render(Segmented, { name: 'v', label: 'View', options, value: 'list', testid: 'v', onchange });
		expect(screen.getByRole('radiogroup', { name: 'View' })).toBeInTheDocument();
		const list = screen.getByRole('radio', { name: 'List 4' });
		const gallery = screen.getByTestId('v-gallery');
		expect(list).toBeChecked();
		list.focus();
		await userEvent.keyboard('{ArrowRight}');
		expect(gallery).toBeChecked();
		expect(onchange).toHaveBeenCalledExactlyOnceWith('gallery');
	});

	it('is a group of toggle buttons with `buttons`', async () => {
		const onchange = vi.fn();
		render(Segmented, { label: 'View', options, value: 'list', buttons: true, onchange });
		expect(screen.getByRole('group', { name: 'View' })).toBeInTheDocument();
		expect(screen.queryByRole('radio')).toBeNull();
		const list = screen.getByRole('button', { name: 'List 4' });
		const gallery = screen.getByRole('button', { name: 'Gallery' });
		expect(list).toHaveAttribute('aria-pressed', 'true');
		expect(list.querySelector('svg')).not.toBeNull();
		await userEvent.click(gallery);
		expect(onchange).toHaveBeenCalledExactlyOnceWith('gallery');
		expect(gallery).toHaveAttribute('aria-pressed', 'true');
		expect(list).toHaveAttribute('aria-pressed', 'false');
	});

	it.each([true, false])('can be disabled (buttons: %s)', async (buttons) => {
		const onchange = vi.fn();
		render(Segmented, { label: 'View', options, value: 'list', buttons, disabled: true, onchange });
		for (const option of screen.getAllByRole(buttons ? 'button' : 'radio')) {
			expect(option).toBeDisabled();
			await userEvent.click(option);
		}
		expect(onchange).not.toHaveBeenCalled();
	});
});

describe('Chip', () => {
	it('says whether it is on, and carries its count', async () => {
		const onclick = vi.fn();
		const { rerender } = render(Chip, { children: words('TMDB'), count: 0, onclick });
		const chip = screen.getByRole('button', { name: /TMDB\s*0/ });
		expect(chip).toHaveAttribute('aria-pressed', 'false');
		await rerender({ on: true, small: true });
		expect(chip).toHaveAttribute('aria-pressed', 'true');
		expect(chip).toHaveClass('on', 'small');
		await userEvent.click(chip);
		await rerender({ disabled: true });
		await userEvent.click(chip);
		expect(onclick).toHaveBeenCalledOnce();
	});
});

describe('Switch', () => {
	it('turns on and off by pointer and by keyboard', async () => {
		const onchange = vi.fn();
		render(Switch, { label: 'Use proxy', onchange });
		const toggle = screen.getByRole('switch', { name: 'Use proxy' });
		expect(toggle).toHaveAttribute('aria-checked', 'false');
		await userEvent.click(toggle);
		expect(toggle).toHaveAttribute('aria-checked', 'true');
		await userEvent.keyboard(' ');
		expect(toggle).toHaveAttribute('aria-checked', 'false');
		expect(onchange.mock.calls).toEqual([[true], [false]]);
	});

	it('does nothing while disabled', async () => {
		const onchange = vi.fn();
		render(Switch, { label: 'Use proxy', disabled: true, onchange });
		const toggle = screen.getByRole('switch');
		expect(toggle).toBeDisabled();
		await userEvent.click(toggle);
		expect(onchange).not.toHaveBeenCalled();
	});
});

describe('A switch in a row', () => {
	it('is named by the label and described by the note, not by "On" and "Off"', async () => {
		render(SwitchRows);
		const toggle = screen.getByRole('switch', { name: 'Run new movies' });
		expect(toggle).toHaveAccessibleDescription('Applies to: Movies added by a sync');
		await userEvent.click(toggle);
		expect(toggle).toHaveTextContent('On');
		expect(toggle).toBeChecked();
		expect(toggle).toHaveAccessibleName('Run new movies');
	});

	it('is not pressed by a press on the label', async () => {
		const onchange = vi.fn();
		render(SwitchRows, { onchange });
		await userEvent.click(screen.getByText('Run new movies'));
		expect(onchange).not.toHaveBeenCalled();
	});

	it('keeps its own words when the label is taken by the control before it', () => {
		render(SwitchRows);
		expect(screen.getByRole('switch', { name: 'Two switches' })).toBeInTheDocument();
		expect(screen.getByRole('switch', { name: 'Second' })).toBeInTheDocument();
		expect(screen.getByRole('textbox', { name: 'Port' })).toBeInTheDocument();
		expect(screen.getByRole('switch', { name: 'Use default' })).toBeInTheDocument();
	});

	it('can be named by words elsewhere on the page', () => {
		render(SwitchRows);
		expect(screen.getByRole('switch', { name: 'fanart.tv Used in runs' })).toBeInTheDocument();
	});
});

describe('Checkbox', () => {
	it('is a real checkbox: its label ticks it, and so does the space bar', async () => {
		const onchange = vi.fn();
		render(Checkbox, { label: 'Unavailable', testid: 'box', onchange });
		const box = screen.getByRole('checkbox', { name: 'Unavailable' });
		expect(box).toBe(screen.getByTestId('box'));
		await userEvent.click(screen.getByText('Unavailable'));
		expect(box).toBeChecked();
		box.focus();
		await userEvent.keyboard(' ');
		expect(box).not.toBeChecked();
		expect(onchange.mock.calls).toEqual([[true], [false]]);
	});

	it('does nothing while disabled', async () => {
		const onchange = vi.fn();
		render(Checkbox, { label: 'Unavailable', checked: true, disabled: true, onchange });
		await userEvent.click(screen.getByText('Unavailable'));
		expect(screen.getByRole('checkbox')).toBeChecked();
		expect(onchange).not.toHaveBeenCalled();
	});
});

describe('ListButton', () => {
	it('is a button that says it is chosen as its list asks, with its badges at the end', async () => {
		const onclick = vi.fn();
		const { rerender } = render(ListButton, {
			'aria-pressed': false,
			onclick,
			children: words('Title only'),
			end: markup('<b>Active</b>')
		});
		const button = screen.getByRole('button', { name: /^Title only\s*Active$/, pressed: false });
		expect(button).toHaveAttribute('type', 'button');
		expect(button).not.toHaveClass('on');
		expect(screen.getByText('Active').closest('.end')).not.toBeNull();
		await userEvent.click(button);
		expect(onclick).toHaveBeenCalledOnce();
		await rerender({ on: true, 'aria-pressed': true });
		expect(button).toHaveClass('on');
		expect(button).toHaveAttribute('aria-pressed', 'true');
	});

	it('leaves the end out when it has none, and is not pressed while disabled', async () => {
		const onclick = vi.fn();
		render(ListButton, { disabled: true, onclick, children: words('Textless') });
		const button = screen.getByRole('button', { name: 'Textless' });
		expect(button.querySelector('.end')).toBeNull();
		await userEvent.click(button);
		expect(onclick).not.toHaveBeenCalled();
	});
});

describe('Tag', () => {
	it('names what its button removes', async () => {
		const onRemove = vi.fn();
		render(Tag, { label: 'A Pixar Film', onRemove });
		expect(screen.getByText('A Pixar Film')).toBeInTheDocument();
		await userEvent.click(screen.getByRole('button', { name: 'Remove A Pixar Film' }));
		expect(onRemove).toHaveBeenCalledOnce();
	});
});
