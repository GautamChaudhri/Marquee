import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Button from './Button.svelte';
import { words } from './testing.ts';

describe('Button', () => {
	it('is a plain button that does not submit, and passes its attributes on', async () => {
		const onclick = vi.fn();
		render(Button, { children: words('Test'), onclick, 'data-testid': 'test' });
		const button = screen.getByRole('button', { name: 'Test' });
		expect(button).toHaveAttribute('type', 'button');
		expect(button).toHaveAttribute('data-testid', 'test');
		expect(button).not.toHaveAttribute('aria-pressed');
		button.focus();
		await userEvent.keyboard('{Enter}');
		await userEvent.click(button);
		expect(onclick).toHaveBeenCalledTimes(2);
	});

	it.each(['primary', 'secondary', 'good', 'danger', 'link', 'dashed'] as const)(
		'draws the %s variant in each size',
		(variant) => {
			for (const size of ['sm', 'md', 'lg'] as const) {
				const { unmount } = render(Button, { children: words('Save'), variant, size });
				expect(screen.getByRole('button')).toHaveClass('btn', variant, size);
				unmount();
			}
		}
	);

	it('cannot be pressed while disabled or busy, and says it is busy', async () => {
		const onclick = vi.fn();
		const { rerender } = render(Button, { children: words('Save'), onclick, disabled: true });
		const button = screen.getByRole('button', { name: 'Save' });
		expect(button).toBeDisabled();
		expect(button).not.toHaveAttribute('aria-busy');
		await rerender({ disabled: false, busy: true });
		expect(button).toBeDisabled();
		expect(button).toHaveAttribute('aria-busy', 'true');
		expect(button.querySelector('.spin svg')).not.toBeNull();
		expect(button).toHaveTextContent(/^Save$/);
		await userEvent.click(button);
		expect(onclick).not.toHaveBeenCalled();
	});

	it('is a toggle with `pressed`, or with the attribute a page gives it', async () => {
		const { rerender } = render(Button, { children: words('Select'), pressed: false });
		const button = screen.getByRole('button', { name: 'Select' });
		expect(button).toHaveAttribute('aria-pressed', 'false');
		await rerender({ pressed: true });
		expect(button).toHaveAttribute('aria-pressed', 'true');
		await rerender({ pressed: undefined, 'aria-pressed': true });
		expect(button).toHaveAttribute('aria-pressed', 'true');
	});

	it('is a link with `href`, which a disabled or busy one does not have', async () => {
		const onclick = vi.fn((event: Event) => event.preventDefault());
		const { rerender } = render(Button, {
			children: words('Review'),
			href: '/review',
			onclick,
			variant: 'primary'
		});
		const link = screen.getByRole('link', { name: 'Review' });
		expect(link).toHaveAttribute('href', '/review');
		expect(link).toHaveClass('btn', 'primary');
		expect(screen.queryByRole('button')).toBeNull();
		await userEvent.click(link);
		expect(onclick).toHaveBeenCalledOnce();
		for (const props of [
			{ disabled: true, busy: false },
			{ disabled: false, busy: true }
		]) {
			await rerender(props);
			const off = screen.getByRole('link', { name: 'Review' });
			expect(off).not.toHaveAttribute('href');
			expect(off).toHaveAttribute('aria-disabled', 'true');
			await userEvent.click(off);
			expect(onclick).toHaveBeenCalledOnce();
		}
	});

	it('draws an icon alone in a circle, under its own name', async () => {
		const { rerender } = render(Button, { icon: 'x', 'aria-label': 'Close', look: 'bare' });
		const button = screen.getByRole('button', { name: 'Close' });
		expect(button).toHaveClass('round', 'bare');
		expect(button.querySelectorAll('svg')).toHaveLength(1);
		await rerender({ look: 'overlay', busy: true });
		expect(button).toHaveClass('round', 'overlay');
		// The turning mark takes the icon's place: a circle has room for one.
		expect(button.querySelectorAll('svg')).toHaveLength(1);
		expect(button.querySelector('.spin')).not.toBeNull();
	});
});
