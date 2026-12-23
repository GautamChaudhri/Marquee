import { render, screen, within } from '@testing-library/svelte';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Badge from './Badge.svelte';
import Card from './Card.svelte';
import CardFoot from './CardFoot.svelte';
import CardHead from './CardHead.svelte';
import CountDot from './CountDot.svelte';
import FactList from './FactList.svelte';
import GroupHeading from './GroupHeading.svelte';
import LoadMore from './LoadMore.svelte';
import Nav from './Nav.svelte';
import Note from './Note.svelte';
import Notice from './Notice.svelte';
import PageHeader from './PageHeader.svelte';
import PosterPlaceholder from './PosterPlaceholder.svelte';
import Row from './Row.svelte';
import StatCard from './StatCard.svelte';
import Status from './Status.svelte';
import Table from './Table.svelte';
import TextLink from './TextLink.svelte';
import Toolbar from './Toolbar.svelte';
import TopBar from './TopBar.svelte';
import { markup, words } from './testing.ts';

describe('Card and its parts', () => {
	it('is a region named by its title', () => {
		render(Card, { labelledby: 'radarr', testid: 'card', children: words('Rows') });
		render(CardHead, {
			id: 'radarr',
			title: 'Radarr',
			as: 'h3',
			children: words('Connected'),
			actions: markup('<button>Test</button>')
		});
		expect(screen.getByRole('heading', { name: 'Radarr', level: 3 })).toHaveAttribute(
			'id',
			'radarr'
		);
		expect(screen.getByRole('region', { name: 'Radarr' })).toBe(screen.getByTestId('card'));
		expect(screen.getByText('Test').closest('.actions')).not.toBeNull();
		expect(screen.getByText('Connected').closest('.facts')).not.toBeNull();
	});

	it("says the engine's term under its title, and only when it has one", () => {
		const { unmount } = render(CardHead, { title: 'Training posters', term: 'exemplars' });
		const head = screen.getByRole('heading', { level: 2 });
		expect(head.querySelector('.term')).toHaveTextContent('exemplars');
		expect(head.closest('.head')).toHaveClass('termed');
		unmount();
		render(CardHead, { title: 'Taste map' });
		expect(screen.getByRole('heading', { name: 'Taste map' }).querySelector('.term')).toBeNull();
		expect(screen.getByRole('heading').closest('.head')).not.toHaveClass('termed');
	});

	it('has a third column in a row only when something is there', () => {
		render(Row, { label: 'Version', testid: 'plain', children: words('7.0.3') });
		render(Row, {
			label: 'Last sync',
			testid: 'ended',
			children: words('10:55 AM'),
			end: markup('<button>Sync now</button>')
		});
		expect(screen.getByTestId('plain').children).toHaveLength(2);
		expect(screen.getByTestId('plain')).not.toHaveClass('ended');
		expect(screen.getByTestId('ended').children).toHaveLength(3);
		expect(screen.getByTestId('ended')).toHaveClass('ended');
	});

	it('knows when nothing stands between the label and the end', async () => {
		const end = markup('<button>Off</button>');
		const { rerender } = render(Row, { label: 'Used in runs', testid: 'row', end });
		const row = screen.getByTestId('row');
		expect(row).toHaveClass('bare');
		await rerender({ note: 'Saved at once' });
		expect(row).not.toHaveClass('bare');
		await rerender({ note: null, error: 'Not saved' });
		expect(row).not.toHaveClass('bare');
		await rerender({ error: null, children: words('Always') });
		expect(row).not.toHaveClass('bare');
	});

	it('puts the label at the top of a tall value, and stays in one line on a phone, when told', async () => {
		const { rerender } = render(Row, {
			label: 'Password',
			testid: 'row',
			children: words('Fields')
		});
		const row = screen.getByTestId('row');
		expect(row).not.toHaveClass('top');
		expect(row).not.toHaveClass('compact');
		await rerender({ top: true, compact: true });
		expect(row).toHaveClass('top', 'compact');
	});

	it('sets a removal apart, before the note and the actions', () => {
		const { container } = render(CardFoot, {
			removal: markup('<button>Remove</button>'),
			children: words('No changes'),
			actions: markup('<button>Save</button>')
		});
		const parts = [...container.querySelector('.foot')!.children].map((part) => part.textContent);
		expect(parts).toEqual(['Remove', 'No changes', 'Save']);
		expect(screen.getByText('Save').closest('.actions')).not.toContainElement(
			screen.getByText('Remove')
		);
	});

	it('puts the note at the left of the foot and the actions at the right', () => {
		render(CardFoot, {
			children: words('No changes'),
			actions: markup('<button>Save</button>')
		});
		expect(screen.getByText('No changes').closest('.note')).not.toBeNull();
		expect(screen.getByText('Save').closest('.actions')).not.toBeNull();
	});
});

describe('Page parts', () => {
	it('heads a page with a way back, a title, facts, and actions', () => {
		render(PageHeader, {
			title: 'Alien',
			back: { href: '/', label: 'Library' },
			children: words('1979'),
			actions: markup('<button>Run</button>')
		});
		expect(screen.getByRole('heading', { name: 'Alien', level: 1 })).toBeInTheDocument();
		expect(screen.getByRole('link', { name: 'Library' })).toHaveAttribute('href', '/');
		expect(screen.getByText('1979')).toBeInTheDocument();
		expect(screen.getByRole('button', { name: 'Run' })).toBeInTheDocument();
	});

	it('is the way back alone while the page has no title', () => {
		render(PageHeader, { title: null, back: { href: '/', label: 'Library' } });
		expect(screen.getByRole('link', { name: 'Library' })).toHaveAttribute('href', '/');
		expect(screen.queryByRole('heading')).toBeNull();
	});

	it('links its title to what it names, when told where that is', () => {
		render(PageHeader, { title: 'Alien', href: '/movies/1' });
		const heading = screen.getByRole('heading', { name: 'Alien', level: 1 });
		expect(within(heading).getByRole('link', { name: 'Alien' })).toHaveAttribute(
			'href',
			'/movies/1'
		);
	});

	it('heads a group of cards', () => {
		render(GroupHeading, { title: 'Media apps', id: 'apps' });
		expect(screen.getByRole('heading', { name: 'Media apps', level: 2 })).toHaveAttribute(
			'id',
			'apps'
		);
	});

	it('keeps filters and actions in two groups', () => {
		render(Toolbar, {
			label: 'Library',
			children: markup('<input aria-label="Search">'),
			actions: markup('<button>Sync now</button>')
		});
		const bar = screen.getByRole('group', { name: 'Library' });
		expect(bar.children).toHaveLength(2);
		expect(within(bar.children[1] as HTMLElement).getByRole('button')).toHaveTextContent(
			'Sync now'
		);
	});

	it('marks the current place in the navigation, and what waits there', () => {
		render(Nav, {
			items: [
				{ href: '/review', label: 'Review', icon: 'eye', active: true, count: 4 },
				{ href: '/taste', label: 'Taste', icon: 'taste', active: false, count: null }
			]
		});
		const review = screen.getByRole('link', { name: 'Review Awaiting review: 4' });
		expect(review).toHaveAttribute('aria-current', 'page');
		// The number is read out; it has no tooltip of its own beside the link's.
		expect(review.querySelectorAll('[title]')).toHaveLength(0);
		expect(screen.getByRole('link', { name: 'Taste' })).not.toHaveAttribute('aria-current');
	});

	it('has the theme and signing out in the top bar', () => {
		render(TopBar, { title: 'Library' });
		expect(screen.getByTestId('theme-toggle')).toHaveAccessibleName('Switch to light theme');
		const out = screen.getByRole('button', { name: 'Sign out' });
		expect(out).toHaveAttribute('type', 'submit');
		expect(out.closest('form')).toHaveAttribute('action', '/signout');
	});
});

describe('Facts and states', () => {
	it('lists facts by label, as words or as what a snippet draws', () => {
		render(FactList, {
			testid: 'facts',
			facts: [
				{ label: 'Movies', value: 0, testid: 'movies' },
				{ label: 'State', value: words('Ready') }
			]
		});
		expect(screen.getAllByRole('term').map((el) => el.textContent)).toEqual(['Movies', 'State']);
		expect(screen.getByTestId('movies')).toHaveTextContent(/^0$/);
		expect(screen.getAllByRole('definition')[1]).toHaveTextContent('Ready');
	});

	it('says a state once: the dot beside the word is for the eye only', () => {
		render(Status, { tone: 'good', label: 'Connected', testid: 'state', pill: true });
		const state = screen.getByTestId('state');
		expect(state).toHaveTextContent(/^Connected$/);
		expect(state).toHaveClass('good', 'pill');
		expect(state.querySelector('.dot')).toHaveAttribute('aria-hidden', 'true');
	});

	it('pulses its dot only while something goes on', async () => {
		const { rerender } = render(Status, { tone: 'info', label: 'Running', testid: 'state' });
		expect(screen.getByTestId('state')).not.toHaveClass('live');
		await rerender({ live: true });
		expect(screen.getByTestId('state')).toHaveClass('live');
		expect(screen.getByTestId('state')).toHaveTextContent(/^Running$/);
	});

	it('takes every tone in a badge, outlined or filled', () => {
		for (const tone of [
			'neutral',
			'gold',
			'good',
			'warn',
			'low',
			'bad',
			'info',
			'queue',
			'purple'
		] as const) {
			const { unmount } = render(Badge, { tone, filled: true, testid: 'b', children: words(tone) });
			expect(screen.getByTestId('b')).toHaveClass('badge', tone, 'filled');
			unmount();
		}
	});

	it('lets the words of a badge take a second line with `wrap`', async () => {
		const { rerender } = render(Badge, { testid: 'b', children: words('Deployed by') });
		expect(screen.getByTestId('b')).not.toHaveClass('wrap');
		await rerender({ wrap: true });
		expect(screen.getByTestId('b')).toHaveClass('badge', 'wrap');
	});

	it('counts in a dot, and says what for a screen reader', () => {
		render(CountDot, { count: 3, label: 'Variants', inline: true, testid: 'n' });
		expect(screen.getByTestId('n')).toHaveTextContent('Variants: 3');
		expect(screen.getByTestId('n')).toHaveAttribute('title', 'Variants: 3');
	});

	it('takes the fill of a colour token, outlined or filled', async () => {
		const { rerender } = render(Badge, {
			token: '--land-top',
			testid: 'b',
			children: words('Top pick')
		});
		const badge = screen.getByTestId('b');
		expect(badge).toHaveClass('token');
		expect(badge.style.getPropertyValue('--badge')).toBe('var(--land-top)');
		await rerender({ filled: true });
		expect(badge).toHaveClass('token', 'filled');
	});

	it('names a table and heads its columns', () => {
		render(Table, {
			label: 'Jobs',
			dense: true,
			head: markup('<th>Job</th>'),
			children: markup('<tr aria-selected="true"><td>Sync</td></tr>')
		});
		const table = screen.getByRole('table', { name: 'Jobs' });
		expect(table).toHaveClass('dense');
		expect(within(table).getByRole('columnheader', { name: 'Job' })).toBeInTheDocument();
		expect(within(table).getByRole('cell', { name: 'Sync' })).toBeInTheDocument();
	});

	it('takes rows in groups, each in a body of its own, with `grouped`', () => {
		render(Table, {
			label: 'Jobs',
			grouped: true,
			children: markup('<tbody data-testid="day"></tbody>')
		});
		expect(within(screen.getByRole('table')).getAllByRole('rowgroup')).toEqual([
			screen.getByTestId('day')
		]);
	});

	it('shows a figure, and is one button when it opens more', async () => {
		const onclick = vi.fn();
		const { rerender } = render(StatCard, { label: 'Jobs', value: '128' });
		expect(screen.queryByRole('button')).toBeNull();
		await rerender({ onclick });
		await userEvent.click(screen.getByRole('button', { name: /Jobs\s*128/ }));
		expect(onclick).toHaveBeenCalledOnce();
	});

	it('stands in for a missing poster', () => {
		render(PosterPlaceholder);
		expect(screen.getByText('No poster')).toBeInTheDocument();
		expect(screen.getByText('No poster')).not.toHaveClass('small');
		render(PosterPlaceholder, { label: 'Not found', small: true });
		expect(screen.getByText('Not found')).toHaveClass('small');
	});
});

describe('LoadMore', () => {
	/** The observers made so far, newest last, with what each was asked for. */
	let made: { margin: string | undefined; live: boolean; see: (inView: boolean) => void }[] = [];

	beforeEach(() => {
		made = [];
		vi.stubGlobal(
			'IntersectionObserver',
			class {
				#entry: (typeof made)[number];
				constructor(
					heard: (entries: { isIntersecting: boolean }[]) => void,
					options?: { rootMargin?: string }
				) {
					this.#entry = {
						margin: options?.rootMargin,
						live: true,
						see: (inView) => heard([{ isIntersecting: inView }])
					};
					made.push(this.#entry);
				}
				observe() {}
				disconnect() {
					this.#entry.live = false;
				}
			}
		);
	});
	afterEach(() => vi.unstubAllGlobals());

	it('asks for more as it comes into view, once a page', async () => {
		const onMore = vi.fn();
		const { rerender } = render(LoadMore, { onMore });
		made[0].see(false);
		expect(onMore).not.toHaveBeenCalled();
		made[0].see(true);
		expect(onMore).toHaveBeenCalledTimes(1);
		// While the page loads nothing is watched; once it is in, where it stands is read anew.
		await rerender({ busy: true });
		expect(made.filter((observer) => observer.live)).toHaveLength(0);
		await rerender({ busy: false });
		expect(onMore).toHaveBeenCalledTimes(1);
		made[1].see(true);
		expect(onMore).toHaveBeenCalledTimes(2);
	});

	it('starts early by `rootMargin`, and waits for a press while paused', async () => {
		const onMore = vi.fn();
		render(LoadMore, { onMore, rootMargin: '600px 0px' });
		expect(made[0].margin).toBe('600px 0px');
		render(LoadMore, { onMore, paused: true, label: 'Again' });
		expect(made).toHaveLength(1);
		await userEvent.click(screen.getByRole('button', { name: 'Again' }));
		expect(onMore).toHaveBeenCalledTimes(1);
	});
});

describe('Notice', () => {
	it('is an alert when something failed, a status otherwise', () => {
		render(Notice, { message: 'Nothing awaiting review.' });
		render(Notice, { tone: 'bad', message: 'Failed to load.' });
		expect(screen.getByRole('status')).toHaveTextContent('Nothing awaiting review.');
		expect(screen.getByRole('alert')).toHaveTextContent('Failed to load.');
	});

	it('takes a test id', () => {
		render(Notice, { message: 'Movies: None', testid: 'empty' });
		expect(screen.getByRole('status')).toBe(screen.getByTestId('empty'));
	});

	it('offers "Try again" with `onRetry`, in the plain form too', async () => {
		const onRetry = vi.fn();
		render(Notice, { tone: 'bad', plain: true, message: 'Failed to load.', onRetry });
		expect(screen.getByRole('alert')).toHaveClass('plain');
		await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
		expect(onRetry).toHaveBeenCalledOnce();
	});
});

describe('TextLink', () => {
	it('is a link with an address, and a button without one', async () => {
		const onclick = vi.fn();
		render(TextLink, { href: '/activity', children: words('Open activity') });
		render(TextLink, { onclick, children: words('Change') });
		expect(screen.getByRole('link', { name: 'Open activity' })).toHaveAttribute(
			'href',
			'/activity'
		);
		const button = screen.getByRole('button', { name: 'Change' });
		expect(button).toHaveAttribute('type', 'button');
		await userEvent.click(button);
		expect(onclick).toHaveBeenCalledOnce();
	});

	it('goes nowhere and does nothing while disabled', async () => {
		const onclick = vi.fn();
		render(TextLink, { href: '/activity', disabled: true, onclick, children: words('Open') });
		const link = screen.getByRole('link', { name: 'Open' });
		expect(link).not.toHaveAttribute('href');
		expect(link).toHaveAttribute('aria-disabled', 'true');
		await userEvent.click(link);
		expect(onclick).not.toHaveBeenCalled();
	});

	it('is marked as being inside a line of text with `inline`', () => {
		render(TextLink, { href: '/activity', inline: true, children: words('Open') });
		expect(screen.getByRole('link', { name: 'Open' })).toHaveClass('inline');
	});
});

describe('Note', () => {
	it('is a quiet line, read aloud only when it changes under the reader', async () => {
		const { rerender } = render(Note, {
			testid: 'note',
			children: markup('<span>Target: TMDB</span>')
		});
		expect(screen.queryByRole('status')).toBeNull();
		await rerender({ live: true, tone: 'bad' });
		expect(screen.getByRole('status')).toHaveTextContent('Target: TMDB');
		expect(screen.getByTestId('note')).toHaveClass('bad');
	});
});
