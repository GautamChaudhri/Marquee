import { render, screen } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { dismiss, toast, toasts } from '#lib/stores/toast.ts';
import ConfirmDialog from './ConfirmDialog.svelte';
import Modal from './Modal.svelte';
import ModalHead from './ModalHead.svelte';
import Toasts from './Toasts.svelte';
import { markup, words } from './testing.ts';

describe('Modal', () => {
	it('pads and scrolls the children between a head and a foot', () => {
		render(Modal, {
			label: 'Profile',
			onClose: vi.fn(),
			head: words('Head'),
			foot: markup('<button>Save</button>'),
			footStart: markup('<button>Delete</button>'),
			children: words('Body')
		});
		const dialog = screen.getByRole('dialog', { name: 'Profile' });
		expect(dialog).toHaveFocus();
		expect(screen.getByText('Body').closest('.body')).not.toBeNull();
		expect(screen.getByText('Save').closest('.foot .end')).not.toBeNull();
		expect(screen.getByText('Delete').closest('.foot .start')).not.toBeNull();
	});

	it('leaves the padding and the scrolling to the children when it is flush', async () => {
		const { rerender } = render(Modal, {
			label: 'Profile',
			onClose: vi.fn(),
			head: words('Head'),
			children: words('Body')
		});
		const body = screen.getByText('Body').closest('.body');
		expect(body).not.toHaveClass('flush');
		await rerender({ flush: true });
		expect(body).toHaveClass('flush');
	});

	it('leaves the children alone without a head or a foot', () => {
		render(Modal, { label: 'Profile', onClose: vi.fn(), children: words('Body') });
		expect(screen.getByText('Body').parentElement).toBe(screen.getByRole('dialog'));
	});

	it('closes on Escape, and on a click beside it but not in it', async () => {
		const onClose = vi.fn();
		render(Modal, { label: 'Profile', onClose, children: words('Body') });
		await userEvent.keyboard('{Escape}');
		expect(onClose).toHaveBeenCalledOnce();
		await userEvent.click(screen.getByText('Body'));
		expect(onClose).toHaveBeenCalledOnce();
		await userEvent.click(document.querySelector('.backdrop')!);
		expect(onClose).toHaveBeenCalledTimes(2);
	});

	it('is not inside a button, where a screen reader could not reach it', () => {
		render(Modal, { label: 'Profile', onClose: vi.fn(), children: words('Body') });
		expect(screen.getByRole('dialog').closest('[role="button"], button')).toBeNull();
	});
});

describe('ModalHead', () => {
	it('has the title as a heading, and a close button that can be held', async () => {
		const onClose = vi.fn();
		const { rerender } = render(ModalHead, { label: 'Profile', count: '12', onClose });
		expect(screen.getByRole('heading', { name: 'Profile' })).toBeInTheDocument();
		const close = screen.getByRole('button', { name: 'Close' });
		await userEvent.click(close);
		await rerender({ closable: false });
		expect(close).toBeDisabled();
		expect(onClose).toHaveBeenCalledOnce();
	});
});

describe('ConfirmDialog', () => {
	const props = () => ({
		open: true,
		title: 'Remove webhook?',
		message: 'Its address is deleted.',
		confirmLabel: 'Remove',
		onConfirm: vi.fn(),
		onCancel: vi.fn()
	});

	it('asks, and answers with its two buttons', async () => {
		const given = props();
		render(ConfirmDialog, given);
		const dialog = screen.getByRole('dialog', { name: 'Remove webhook?' });
		expect(dialog).toHaveAttribute('aria-modal', 'true');
		expect(dialog).toHaveTextContent('Its address is deleted.');
		await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
		expect(given.onConfirm).toHaveBeenCalledOnce();
		await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
		expect(given.onCancel).toHaveBeenCalledOnce();
	});

	it.each([
		['gold', 'primary'],
		['good', 'good'],
		['bad', 'danger']
	] as const)('colours the %s act', (tone, variant) => {
		render(ConfirmDialog, { ...props(), tone });
		expect(screen.getByRole('button', { name: 'Remove' })).toHaveClass(variant);
	});

	it('cancels on Escape, and leaves the popup beneath it open', async () => {
		const onClose = vi.fn();
		render(Modal, { label: 'Beneath', onClose, children: words('Body') });
		const given = props();
		const { rerender } = render(ConfirmDialog, given);
		await userEvent.keyboard('{Escape}');
		expect(given.onCancel).toHaveBeenCalledOnce();
		expect(onClose).not.toHaveBeenCalled();
		await rerender({ open: false });
		await userEvent.keyboard('{Escape}');
		expect(onClose).toHaveBeenCalledOnce();
	});

	it('cannot be left while it works, and its button keeps its name', async () => {
		const given = props();
		render(ConfirmDialog, { ...given, busy: true });
		// The turning mark is for sight only: it adds nothing to the name.
		const act = screen.getByRole('button', { name: given.confirmLabel });
		expect(act).toBeDisabled();
		expect(act.querySelector('.spinner, .spin')?.getAttribute('aria-hidden')).toBe('true');
		expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled();
		expect(screen.getByRole('button', { name: 'Close' })).toBeDisabled();
		await userEvent.keyboard('{Escape}');
		await userEvent.click(document.querySelector('.backdrop')!);
		expect(given.onCancel).not.toHaveBeenCalled();
	});

	it('keeps its keys to itself, so a page shortcut does not fire behind it', async () => {
		const heard = vi.fn();
		window.addEventListener('keydown', heard);
		render(ConfirmDialog, props());
		expect(screen.getByRole('dialog')).toHaveFocus();
		await userEvent.keyboard('n');
		window.removeEventListener('keydown', heard);
		expect(heard).not.toHaveBeenCalled();
	});

	it('gives the focus back when it closes', async () => {
		const opener = document.createElement('button');
		document.body.append(opener);
		opener.focus();
		const { rerender } = render(ConfirmDialog, props());
		expect(opener).not.toHaveFocus();
		await rerender({ open: false });
		expect(opener).toHaveFocus();
		opener.remove();
	});
});

describe('Toasts', () => {
	it('shows a message until it is closed', async () => {
		toasts.set([]);
		render(Toasts);
		toast('Saved.', 'good', 0);
		expect(await screen.findByText('Saved.')).toBeInTheDocument();
		await userEvent.click(screen.getByRole('button', { name: 'Close message' }));
		expect(screen.queryByText('Saved.')).toBeNull();
		dismiss(0);
	});
});
