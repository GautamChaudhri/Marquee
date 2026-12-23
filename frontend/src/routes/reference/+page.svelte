<script lang="ts">
	/** Every shared component of `lib/ui/`, in every variant, size, and state, in the theme in
	 *  use: what a new page is built from. Shown only while developer mode is on. It reads
	 *  nothing but that, and every control here changes only this page. */
	import { onMount } from 'svelte';
	import { developerMode, readAccess } from '#lib/stores/access.ts';
	import { toast } from '#lib/stores/toast.ts';
	import Badge from '#lib/ui/Badge.svelte';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardFoot from '#lib/ui/CardFoot.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Checkbox from '#lib/ui/Checkbox.svelte';
	import Chip from '#lib/ui/Chip.svelte';
	import ConfirmDialog from '#lib/ui/ConfirmDialog.svelte';
	import CountDot from '#lib/ui/CountDot.svelte';
	import FactList from '#lib/ui/FactList.svelte';
	import Field from '#lib/ui/Field.svelte';
	import GroupHeading from '#lib/ui/GroupHeading.svelte';
	import Icon, { ICON_NAMES } from '#lib/ui/Icon.svelte';
	import InfoTip from '#lib/ui/InfoTip.svelte';
	import LabelTerm from '#lib/ui/LabelTerm.svelte';
	import ListButton from '#lib/ui/ListButton.svelte';
	import LoadMore from '#lib/ui/LoadMore.svelte';
	import Modal from '#lib/ui/Modal.svelte';
	import ModalHead from '#lib/ui/ModalHead.svelte';
	import Nav, { type NavItem } from '#lib/ui/Nav.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Notice from '#lib/ui/Notice.svelte';
	import PageHeader from '#lib/ui/PageHeader.svelte';
	import PosterPlaceholder from '#lib/ui/PosterPlaceholder.svelte';
	import ProgressBar from '#lib/ui/ProgressBar.svelte';
	import Row from '#lib/ui/Row.svelte';
	import SearchField from '#lib/ui/SearchField.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Select from '#lib/ui/Select.svelte';
	import StatCard from '#lib/ui/StatCard.svelte';
	import Status from '#lib/ui/Status.svelte';
	import StatusDot from '#lib/ui/StatusDot.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import Table from '#lib/ui/Table.svelte';
	import Tabs from '#lib/ui/Tabs.svelte';
	import Tag from '#lib/ui/Tag.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import TextLink from '#lib/ui/TextLink.svelte';
	import Toolbar from '#lib/ui/Toolbar.svelte';
	import TopBar from '#lib/ui/TopBar.svelte';

	let asked = $state(false);
	let failed = $state<string | null>(null);
	async function load() {
		asked = false;
		failed = null;
		const result = await readAccess();
		if (!result.ok) failed = result.message;
		asked = true;
	}
	onMount(() => void load());

	const NAV: NavItem[] = [
		{ href: '/', label: 'Library', icon: 'film', active: true },
		{ href: '/review', label: 'Review', icon: 'eye', active: false, count: 4 },
		{ href: '/taste', label: 'Taste', icon: 'taste', active: false },
		{
			href: '/settings',
			label: 'Settings',
			icon: 'settings',
			active: false,
			alert: 'Radarr: Unreachable'
		}
	];

	const VARIANTS = [
		{ variant: 'secondary', label: 'Secondary' },
		{ variant: 'primary', label: 'Primary' },
		{ variant: 'good', label: 'Good' },
		{ variant: 'danger', label: 'Danger' },
		{ variant: 'link', label: 'Link' },
		{ variant: 'dashed', label: 'Dashed' }
	] as const;
	const TONES = [
		'neutral',
		'gold',
		'good',
		'info',
		'warn',
		'low',
		'bad',
		'queue',
		'purple'
	] as const;
	const STATES = [
		{ tone: 'good', label: 'Connected' },
		{ tone: 'info', label: 'Running' },
		{ tone: 'warn', label: 'Attention' },
		{ tone: 'bad', label: 'Unreachable' },
		{ tone: 'muted', label: 'Not set' }
	] as const;
	const SIZES = [
		{ token: '--fs-title', label: 'Page title', px: '20', weight: 600 },
		{ token: '--fs-popup', label: 'Popup title', px: '17', weight: 600 },
		{ token: '--fs-card', label: 'Card title', px: '15', weight: 600 },
		{ token: '--fs-body', label: 'Page prose and navigation', px: '14', weight: 400 },
		{ token: '--fs-control', label: 'Controls, rows, and tables', px: '13', weight: 400 },
		{ token: '--fs-note', label: 'Notes', px: '12', weight: 400 },
		{
			token: '--fs-label',
			label: 'Field labels, column headings, and badges',
			px: '11.5',
			weight: 400
		},
		{ token: '--fs-count', label: 'Counts in a dot', px: '11', weight: 400 },
		{ token: '--fs-figure', label: 'Figures', px: '28', weight: 600 }
	];

	const TABS: { key: string; label: string; count?: number; disabled?: boolean }[] = [
		{ key: 'ranked', label: 'Ranked', count: 24 },
		{ key: 'rejected', label: 'Rejected', count: 3 },
		{ key: 'history', label: 'History' },
		{ key: 'closed', label: 'Disabled', disabled: true }
	];
	let tab = $state('ranked');

	const THEMES = [
		{ value: 'dark', label: 'Dark' },
		{ value: 'light', label: 'Light' },
		{ value: 'auto', label: 'Auto' }
	];
	const VIEWS = [
		{ value: 'list', label: 'List', icon: 'list', count: 12 },
		{ value: 'gallery', label: 'Gallery', icon: 'grid', count: 12 }
	];
	const PARTLY = [
		{ value: 'dark', label: 'Dark' },
		{ value: 'light', label: 'Light', disabled: true },
		{ value: 'auto', label: 'Auto' }
	];
	const LONG = [
		{ value: 'dark', label: 'Dark at all times' },
		{ value: 'light', label: 'Light at all times' },
		{ value: 'auto', label: 'As the computer is set' }
	];
	let scheme = $state('dark');
	let view = $state('list');

	let on = $state<Record<string, boolean>>({ tmdb: true, fanart: false, small: true });
	let pressed = $state(true);
	let shown = $state(true);
	let hidden = $state(false);
	let ticked = $state(true);
	let unticked = $state(false);

	let title = $state('Alien');
	let secret = $state('not a real key');
	let address = $state('http://radarr.example:7878');
	let limit = $state<number | null>(300);
	let folder = $state('/media/movies/1080p');
	let search = $state('');
	let sort = $state('title');
	const SORTS = [
		{ value: 'title', label: 'Title' },
		{ value: 'year', label: 'Year' },
		{ value: 'added', label: 'Added' }
	];

	const FIELD_STATES = [
		{ size: 'sm', label: 'Small, disabled', disabled: true, error: null },
		{ size: 'sm', label: 'Small, refused', disabled: false, error: 'Title: already in use.' },
		{ size: 'lg', label: 'Large, disabled', disabled: true, error: null },
		{ size: 'lg', label: 'Large, refused', disabled: false, error: 'Title: already in use.' }
	] as const;

	let popup = $state(false);
	let panes = $state(false);
	let picked = $state('Title only');
	let tags = $state(['A Pixar Film', 'Marvel Studios']);
	let closeup = $state(false);
	const QUESTIONS = {
		gold: {
			tone: 'gold',
			title: 'Rebuild map?',
			message: 'The current map stays until the new one is ready.',
			act: 'Rebuild map'
		},
		good: {
			tone: 'good',
			title: 'Replace your poster?',
			message: 'The current poster is backed up first.',
			act: 'Use this poster'
		},
		bad: {
			tone: 'bad',
			title: 'Remove webhook?',
			message: 'Its address is deleted.',
			act: 'Remove'
		},
		more: {
			tone: 'gold',
			title: 'Rename profile',
			message: 'Name: required.',
			act: 'Rename'
		},
		busy: {
			tone: 'gold',
			title: 'Rebuild map?',
			message: 'Closes by itself after 3 seconds.',
			act: 'Rebuild map'
		}
	} as const;
	let question = $state<keyof typeof QUESTIONS | null>(null);
	let newName = $state('');
	const asking = $derived(QUESTIONS[question ?? 'gold']);
	function askBusy() {
		question = 'busy';
		setTimeout(() => (question = null), 3000);
	}
</script>

{#snippet formatNote()}Wildcard: <code>*.example.org</code>{/snippet}
{#snippet formatError()}Host name required after <code>*.</code>{/snippet}

<svelte:head>
	<title>UI reference · Marquee</title>
</svelte:head>

{#if failed}
	<Notice tone="bad" message="Failed to load: {failed}" onRetry={load} />
{:else if $developerMode}
	<div class="page" data-testid="ui-reference">
		<PageHeader title="UI reference" back={{ href: '/settings?tab=general', label: 'Settings' }}>
			Every shared component, in the theme in use. Controls here change only this page.
		</PageHeader>

		<section aria-labelledby="ref-actions">
			<GroupHeading id="ref-actions" title="Actions" />
			<Card>
				<CardHead as="h3" title="Button" />
				{#each VARIANTS as { variant, label } (variant)}
					<Row {label}>
						<div class="set">
							<Button {variant}>{label}</Button>
							<Button {variant} size="sm">Small</Button>
							<Button {variant} size="lg">Large</Button>
							<Button {variant} busy>Busy</Button>
							<Button {variant} disabled>Disabled</Button>
						</div>
					</Row>
				{/each}
				<Row label="Icon only">
					<div class="set">
						<Button icon="refresh" aria-label="Refresh" />
						<Button icon="refresh" aria-label="Refresh, small" size="sm" />
						<Button icon="refresh" aria-label="Refresh, large" size="lg" />
						<Button icon="x" look="bare" aria-label="Close" />
						<Button icon="x" look="bare" aria-label="Close, disabled" disabled />
						<Button icon="trash" variant="danger" aria-label="Remove" />
						<Button icon="refresh" aria-label="Refreshing" busy />
						<Button icon="refresh" aria-label="Refresh, disabled" disabled />
					</div>
				</Row>
				<Row label="Over a picture">
					<div class="picture">
						<Button icon="zoom-in" look="overlay" aria-label="Zoom" />
						<Button icon="zoom-in" look="overlay" size="sm" aria-label="Zoom, small" />
						<Button icon="zoom-in" look="overlay" aria-label="Zoom, disabled" disabled />
					</div>
				</Row>
				<Row label="Pressed">
					<div class="set">
						<Button {pressed} onclick={() => (pressed = !pressed)}>Select</Button>
						<Button pressed={!pressed} size="sm" onclick={() => (pressed = !pressed)}>Small</Button>
						<Button icon="heart" aria-label="Like" {pressed} onclick={() => (pressed = !pressed)} />
						<Button pressed disabled>Disabled</Button>
					</div>
				</Row>
				<Row label="As a link">
					<div class="set">
						<Button href="/reference">Secondary</Button>
						<Button href="/reference" variant="primary">Primary</Button>
						<Button href="/reference" busy>Busy</Button>
						<Button href="/reference" disabled>Disabled</Button>
					</div>
				</Row>
				<Row label="Full width"><Button variant="primary" wide>Primary</Button></Row>
			</Card>
			<Card>
				<CardHead as="h3" title="TextLink" />
				<Row label="In a line of text">
					Last sync: 10:55 AM. <TextLink inline href="/activity">Open activity</TextLink>
				</Row>
				<Row label="As a button">
					Text profile: Standard.
					<TextLink inline onclick={() => toast('Pressed.')}>Change</TextLink>
				</Row>
				<Row label="Alone"><TextLink href="/activity">Open activity</TextLink></Row>
				<Row label="Disabled">
					<div class="set wide">
						<TextLink disabled>Change</TextLink>
						<TextLink disabled href="/activity">Open activity</TextLink>
					</div>
				</Row>
			</Card>
		</section>

		<section aria-labelledby="ref-choices">
			<GroupHeading id="ref-choices" title="Choices" />
			<Card>
				<CardHead as="h3" title="Tabs" />
				<Tabs
					tabs={TABS}
					active={tab}
					label="Example tabs"
					idPrefix="ref"
					onChange={(key) => (tab = key)}
				/>
				{#each TABS as item (item.key)}
					<div
						class="panel"
						role="tabpanel"
						id="ref-panel-{item.key}"
						aria-labelledby="ref-tab-{item.key}"
						hidden={item.key !== tab}
					>
						Panel: {item.label}
					</div>
				{/each}
			</Card>
			<Card>
				<CardHead as="h3" title="Segmented" />
				<Row label="Form choice" labelId="ref-scheme">
					<Segmented
						name="ref-scheme"
						labelledby="ref-scheme"
						options={THEMES}
						bind:value={scheme}
					/>
				</Row>
				<Row label="Small" labelId="ref-scheme-sm">
					<Segmented
						name="ref-scheme-sm"
						labelledby="ref-scheme-sm"
						options={THEMES}
						bind:value={scheme}
						small
					/>
				</Row>
				<Row label="Page view, icon and count">
					<Segmented buttons label="View" options={VIEWS} bind:value={view} />
				</Row>
				<Row label="Page view, small">
					<Segmented buttons small label="View, small" options={VIEWS} bind:value={view} />
				</Row>
				<Row label="Page view, disabled">
					<Segmented buttons disabled label="View, disabled" options={VIEWS} value="list" />
				</Row>
				<Row label="Stacked on a phone" labelId="ref-scheme-long">
					<Segmented
						name="ref-scheme-long"
						labelledby="ref-scheme-long"
						options={LONG}
						bind:value={scheme}
						stack
					/>
				</Row>
				<Row label="One option disabled" labelId="ref-scheme-part">
					<Segmented
						name="ref-scheme-part"
						labelledby="ref-scheme-part"
						options={PARTLY}
						value="dark"
					/>
				</Row>
				<Row label="Disabled" labelId="ref-scheme-off">
					<Segmented
						name="ref-scheme-off"
						labelledby="ref-scheme-off"
						options={THEMES}
						value="dark"
						disabled
					/>
				</Row>
			</Card>
			<Card>
				<CardHead as="h3" title="Chip" />
				<Row label="Filters">
					<div class="set" role="group" aria-label="Source">
						<Chip on={on.tmdb} count={18} onclick={() => (on.tmdb = !on.tmdb)}>TMDB</Chip>
						<Chip on={on.fanart} count={6} onclick={() => (on.fanart = !on.fanart)}>fanart.tv</Chip>
						<Chip count={0} disabled onclick={() => {}}>Mediux</Chip>
						<Chip on count={4} disabled onclick={() => {}}>On, disabled</Chip>
					</div>
				</Row>
				<Row label="Small">
					<div class="set">
						<Chip small on={on.small} onclick={() => (on.small = !on.small)}>Liked</Chip>
						<Chip small on={!on.small} onclick={() => (on.small = !on.small)}>Disliked</Chip>
						<Chip small count={12} onclick={() => {}}>Unrated</Chip>
					</div>
				</Row>
			</Card>
			<Card>
				<CardHead as="h3" title="Switch and Checkbox" />
				<Row label="Switch">
					<div class="set wide">
						<Switch bind:checked={shown} label={shown ? 'On' : 'Off'} />
						<Switch bind:checked={hidden} label={hidden ? 'On' : 'Off'} />
						<Switch checked disabled label="On, disabled" />
						<Switch disabled label="Off, disabled" />
					</div>
				</Row>
				<Row label="Checkbox">
					<div class="set wide">
						<Checkbox bind:checked={ticked} label="Unavailable" />
						<Checkbox bind:checked={unticked} label="Remove stored password" />
						<Checkbox checked disabled label="On, disabled" />
						<Checkbox disabled label="Off, disabled" />
					</div>
				</Row>
			</Card>
		</section>

		<section aria-labelledby="ref-fields">
			<GroupHeading id="ref-fields" title="Fields" />
			<Card>
				<CardHead as="h3" title="Field, TextField, and Select" />
				<div class="fields">
					<Field label="Text"><TextField bind:value={title} /></Field>
					<Field label="Password"><TextField type="password" bind:value={secret} /></Field>
					<Field label="Address"><TextField type="url" bind:value={address} /></Field>
					<Field label="Number" note="Unit: seconds">
						<TextField type="number" min="1" bind:value={limit} />
					</Field>
					<Field label="Path"><TextField mono bind:value={folder} /></Field>
					<Field label="Placeholder"><TextField placeholder="None" /></Field>
					<Field label="Refused" error="Number: from 1 to 600.">
						<TextField type="number" value={900} />
					</Field>
					<Field label="Disabled"><TextField disabled value="Alien" /></Field>
					<Field label="Choice"><Select options={SORTS} bind:value={sort} /></Field>
					<Field label="Choice, grouped">
						<Select bind:value={sort}>
							<optgroup label="Movie">
								{#each SORTS as option (option.value)}
									<option value={option.value}>{option.label}</option>
								{/each}
							</optgroup>
						</Select>
					</Field>
					<Field label="Choice, refused" error="Choice: no longer available.">
						<Select options={SORTS} bind:value={sort} />
					</Field>
					<Field label="Choice, disabled">
						<Select options={SORTS} bind:value={sort} disabled />
					</Field>
					<Field label="Small">
						<div class="set">
							<TextField size="sm" width="84px" bind:value={title} />
							<Select size="sm" options={SORTS} bind:value={sort} aria-label="Sort, small" />
						</div>
					</Field>
					<Field label="Large" large><TextField size="lg" bind:value={title} /></Field>
					<Field label="Choice, large" large>
						<Select size="lg" options={SORTS} bind:value={sort} />
					</Field>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="Small and large fields that cannot be used, or are refused" />
				{#each FIELD_STATES as { size, label, disabled, error } (label)}
					<Row {label} {error}>
						<div class="set">
							<TextField {size} {disabled} width="160px" value="Alien" />
							<Select {size} {disabled} options={SORTS} value="title" aria-label="{label}: sort" />
						</div>
					</Row>
				{/each}
			</Card>
			<Card>
				<CardHead as="h3" title="SearchField" />
				<Row label="Default">
					<div class="search"><SearchField label="Search titles" bind:value={search} /></div>
				</Row>
				<Row label="Small">
					<div class="search">
						<SearchField label="Search titles, small" size="sm" bind:value={search} />
					</div>
				</Row>
				<Row label="Disabled">
					<div class="search"><SearchField label="Search, disabled" disabled /></div>
				</Row>
			</Card>
		</section>

		<section aria-labelledby="ref-layout">
			<GroupHeading id="ref-layout" title="Layout" />
			<Card>
				<CardHead as="h3" title="Nav and TopBar" />
				<!-- Only to look at: the working ones are around this page, and a page has one of each. -->
				<div class="shell" inert aria-hidden="true" data-testid="ref-shell">
					<Nav items={NAV} />
					<TopBar title="Library">
						{#snippet actions()}<Status pill tone="info" label="Running" />{/snippet}
					</TopBar>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="CardHead with a term" term="engine term">
					{#snippet actions()}<Button variant="link">Details</Button>{/snippet}
				</CardHead>
				<Row label="Link action">Ends where the content does</Row>
			</Card>
			<Card labelledby="ref-card">
				<CardHead as="h3" id="ref-card" title="Card, CardHead, Row, and CardFoot">
					<Status tone="good" label="Connected" />
					<span>Checked: 11:02 AM</span>
					{#snippet actions()}
						<Button>Test</Button>
						<Button>Edit</Button>
					{/snippet}
				</CardHead>
				<Row label="Address">http://radarr.example:7878</Row>
				<Row label="Last sync">
					Dec 22, 2026, 10:55 AM
					{#snippet end()}<Button>Sync now</Button>{/snippet}
				</Row>
				<Row label="Use proxy" note="Requests to TMDB, fanart.tv, and Mediux go through it.">
					{#snippet end()}<Switch bind:checked={hidden} label={hidden ? 'On' : 'Off'} />{/snippet}
				</Row>
				<Row label="Port" for="ref-port" error="Port: Whole number, 1 to 65535">
					<TextField type="number" width="90px" value={70000} />
				</Row>
				<Row label="Jobs older than 30 days" compact>
					124
					{#snippet end()}<Button size="sm">Run now</Button>{/snippet}
				</Row>
				<Row label="Bypass" compact>
					{#snippet end()}<Switch bind:checked={shown} label={shown ? 'On' : 'Off'} />{/snippet}
				</Row>
				<Row
					label="Tall value"
					top
					note={formatNote}
					noteTestid="ref-note"
					error={formatError}
					errorTestid="ref-error"
				>
					<div class="fields">
						<Field label="Hosts" note={formatNote}><TextField mono value="*." /></Field>
						<Field label="Port"><TextField type="number" value={8080} /></Field>
					</div>
				</Row>
				<CardFoot>
					{#snippet removal()}<Button variant="danger">Remove</Button>{/snippet}
					No changes
					{#snippet actions()}
						<Button disabled>Revert</Button>
						<Button variant="primary" disabled>Save</Button>
					{/snippet}
				</CardFoot>
			</Card>
			<div class="figures">
				<Card>Pad: md</Card>
				<Card pad="even">Pad: even</Card>
				<Card pad="lg">Pad: lg</Card>
				<Card pad="none"><div class="canvas">Pad: none</div></Card>
			</div>
			<Card>
				<CardHead as="h3" title="Toolbar" />
				<div class="block">
					<Toolbar testid="ref-toolbar">
						<div class="search"><SearchField label="Search the example" /></div>
						<Field label="Sort"><Select options={SORTS} bind:value={sort} /></Field>
						<Checkbox bind:checked={unticked} label="Unavailable" />
						{#snippet actions()}
							<Button>Select</Button>
							<Button variant="primary">Sync now</Button>
						{/snippet}
					</Toolbar>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="ListButton and Tag" />
				<div class="narrow">
					<ListButton
						on={picked === 'Title only'}
						aria-pressed={picked === 'Title only'}
						onclick={() => (picked = 'Title only')}
					>
						Title only
						{#snippet end()}<Badge tone="gold">Active</Badge>{/snippet}
					</ListButton>
					<ListButton
						on={picked === 'Long'}
						aria-pressed={picked === 'Long'}
						onclick={() => (picked = 'Long')}>A name too long for the list it stands in</ListButton
					>
					<ListButton wrap>A name that takes as many lines as it needs</ListButton>
					<ListButton disabled>Disabled</ListButton>
				</div>
				<div class="set">
					{#each tags as tag (tag)}
						<Tag label={tag} onRemove={() => (tags = tags.filter((t) => t !== tag))} />
					{/each}
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="PageHeader and GroupHeading" />
				<div class="block">
					<PageHeader title="Alien" back={{ href: '/', label: 'Library' }}>
						<span>1979</span>
						<Badge tone="gold">Top pick</Badge>
						{#snippet actions()}<Button>Run</Button>{/snippet}
					</PageHeader>
					<PageHeader title="Heat" href="/" />
					<div class="phone" data-testid="page-header-long">
						<PageHeader title="Alien">
							<span>A line of facts too long for the place it stands in, which wraps</span>
							{#snippet actions()}<Button>Run</Button>{/snippet}
						</PageHeader>
					</div>
					<PageHeader title={null} back={{ href: '/', label: 'Library' }} />
					<GroupHeading as="h2" title="Media apps" />
				</div>
			</Card>
		</section>

		<section aria-labelledby="ref-facts">
			<GroupHeading id="ref-facts" title="Facts and states" />
			<Card>
				<CardHead as="h3" title="Status and StatusDot" />
				<Row label="Status">
					<div class="set wide">
						{#each STATES as state (state.tone)}<Status {...state} />{/each}
					</div>
				</Row>
				<Row label="Pill">
					<div class="set">
						{#each STATES as state (state.tone)}<Status {...state} pill />{/each}
						<Status tone="info" label="Running, live" pill live />
					</div>
				</Row>
				<Row label="Dot in a line">
					<div class="set">
						{#each ['gold', 'good', 'info', 'warn', 'bad', 'muted'] as const as tone (tone)}
							<StatusDot inline {tone} label="Example: {tone}" />
						{/each}
					</div>
				</Row>
			</Card>
			<Card>
				<CardHead as="h3" title="Badge" />
				<Row label="Toned">
					<div class="set">
						{#each TONES as tone (tone)}<Badge {tone}>{tone}</Badge>{/each}
					</div>
				</Row>
				<Row label="Filled">
					<div class="set">
						{#each TONES as tone (tone)}<Badge {tone} filled>{tone}</Badge>{/each}
					</div>
				</Row>
				<Row label="Filled, in a narrow place">
					<div class="narrow">
						<Badge tone="warn" filled wrap>Deployed by: Deploy policy</Badge>
					</div>
				</Row>
				<Row label="Color token">
					<div class="set">
						<Badge token="--land-top">Top pick</Badge>
						<Badge token="--land-lower">Designs 6+</Badge>
						<Badge token="--land-gated">Rejected</Badge>
						{#each ['top', 'top3', 'top5', 'lower', 'gated', 'none', 'failed'] as key (key)}
							<Badge token="--land-{key}" filled>{key}</Badge>
						{/each}
					</div>
				</Row>
			</Card>
			<Card>
				<CardHead as="h3" title="CountDot, InfoTip, and LabelTerm" />
				<Row label="Count in a line"><CountDot inline count={4} label="Awaiting review" /></Row>
				<Row label="On a poster">
					<div class="posters">
						<div class="frame">
							<PosterPlaceholder fill label="Poster" />
							<CountDot count={12} label="Variants" />
						</div>
						<div class="frame">
							<PosterPlaceholder fill label="Poster" />
							<StatusDot label="Changed" />
						</div>
					</div>
				</Row>
				<Row label="Line of its own">
					<Note>Target: TMDB</Note>
					<Note tone="good">Test: Delivered</Note>
					<Note tone="warn">Address changed</Note>
					<Note tone="bad">Test: Refused</Note>
				</Row>
				<Row label="Explanation">
					Reliability: 92%
					{#snippet end()}<InfoTip
							label="About reliability"
							text="Share of answers the rules agree with."
						/>{/snippet}
				</Row>
				<Row label="Label and term">
					<div class="set wide">
						<LabelTerm size="sm" label="Small" term="engine term" />
						<LabelTerm size="md" label="Medium" term="engine term" />
						<LabelTerm size="lg" label="Large" term="engine term" />
					</div>
				</Row>
			</Card>
			<Card>
				<CardHead as="h3" title="FactList" />
				<div class="columns">
					<FactList
						facts={[
							{ label: 'Version', value: '7.0.3' },
							{ label: 'Movies', value: 489 },
							{ label: 'Folder', value: '/media/movies/1080p', mono: true }
						]}
					/>
					<FactList
						ruled
						facts={[
							{ label: 'Version', value: '7.0.3' },
							{ label: 'Movies', value: 489 },
							{ label: 'Folder', value: '/media/movies/1080p', mono: true }
						]}
					/>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="Table" />
				{#each [false, true] as dense (dense)}
					<div class="block">
						<Table label={dense ? 'Example, dense' : 'Example'} {dense}>
							{#snippet head()}
								<th>Job</th>
								<th>State</th>
								<th class="num">Run time</th>
							{/snippet}
							<tr
								><td>Sync</td><td><Badge tone="good">Succeeded</Badge></td><td class="num">4 s</td
								></tr
							>
							<tr aria-selected="true"
								><td>Run, selected <span class="second">Alien · Attempt: 1 of 3</span></td><td
									><Badge tone="info">Running</Badge> <Badge>Blind</Badge></td
								><td class="num">38 s</td></tr
							>
							<tr
								><td>Backup</td><td><Badge tone="bad">Failed</Badge></td><td class="num">1 s</td
								></tr
							>
						</Table>
					</div>
				{/each}
				<div class="block">
					<Table label="Example, grouped" dense grouped>
						{#snippet head()}
							<th>Job</th>
							<th>State</th>
						{/snippet}
						{#each [{ day: 'Today', state: 'Queued', tone: 'queue' }, { day: 'Yesterday', state: 'Succeeded', tone: 'good' }] as const as group (group.day)}
							<tbody>
								<tr><th colspan="2" scope="rowgroup">{group.day}</th></tr>
								<tr><td>Sync</td><td><Badge tone={group.tone}>{group.state}</Badge></td></tr>
							</tbody>
						{/each}
					</Table>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="StatCard and ProgressBar" />
				<div class="figures">
					<StatCard label="Jobs, last 24 h" term="all kinds" value="128" />
					<StatCard
						label="Top pick"
						term="blind evaluation"
						value="64"
						unit="%"
						line="Up 3 points"
						tone="good"
					/>
					<StatCard label="Opens more" value="7" line="Awaiting review" onclick={() => {}}>
						<ProgressBar value={0.4} label="Example progress" />
					</StatCard>
				</div>
			</Card>
			<Card>
				<CardHead as="h3" title="Icon" />
				<ul class="icons">
					{#each ICON_NAMES as name (name)}<li><Icon {name} />{name}</li>{/each}
				</ul>
			</Card>
			<Card>
				<CardHead as="h3" title="PosterPlaceholder" />
				<div class="posters block">
					<div class="frame"><PosterPlaceholder /></div>
					<div class="frame"><PosterPlaceholder label="Not found" /></div>
					<div class="thumb"><PosterPlaceholder small label="Not found" /></div>
				</div>
			</Card>
		</section>

		<section aria-labelledby="ref-messages">
			<GroupHeading id="ref-messages" title="Messages and popups" />
			<div class="stack">
				<Notice message="Nothing awaiting review." />
				<Notice tone="loading" message="Loading…" />
				<Notice tone="bad" message="Failed to load: API unreachable" onRetry={() => {}} />
				<Notice message="No connection.">
					{#snippet action()}<Button size="sm">Add connection</Button>{/snippet}
				</Notice>
			</div>
			<Card>
				<CardHead as="h3" title="Notice, plain, in a card" />
				<Notice plain message="No backups yet." />
				<Notice plain tone="loading" message="Loading…" />
				<Notice plain tone="bad" message="Failed to load: API unreachable" onRetry={() => {}} />
			</Card>
			<Card>
				<CardHead as="h3" title="LoadMore" />
				<LoadMore paused onMore={() => toast('Pressed.')} />
				<LoadMore busy onMore={() => {}} />
			</Card>
			<div class="stack">
				<GroupHeading as="h3" title="ModalHead" />
				<Card pad="none">
					<ModalHead label="Training posters" count="149" onClose={() => {}} />
					<ModalHead label="Learned correction" tip="What the popup measures." onClose={() => {}} />
					<ModalHead label="Rebuild" term="taste profile" closable={false} onClose={() => {}} />
				</Card>
			</div>
			<Card>
				<CardHead as="h3" title="Modal, ConfirmDialog, and Toasts" />
				<Row label="Popup">
					<div class="set">
						<Button onclick={() => (popup = true)}>Open popup</Button>
						<Button onclick={() => (panes = true)}>Open panes</Button>
						<Button onclick={() => (closeup = true)}>Open picture</Button>
					</div>
				</Row>
				<Row label="Confirmation">
					<div class="set">
						<Button onclick={() => (question = 'gold')}>Main action</Button>
						<Button onclick={() => (question = 'good')}>Poster choice</Button>
						<Button onclick={() => (question = 'bad')}>Removal</Button>
						<Button onclick={() => (question = 'more')}>With a field</Button>
						<Button onclick={askBusy}>Busy</Button>
					</div>
				</Row>
				<Row label="Toast">
					<div class="set">
						<Button onclick={() => toast('Saved.', 'good')}>Good</Button>
						<Button onclick={() => toast('Not saved: API unreachable', 'bad')}>Bad</Button>
						<Button onclick={() => toast('Sync queued.')}>Neutral</Button>
					</div>
				</Row>
			</Card>
		</section>

		<section aria-labelledby="ref-text">
			<GroupHeading id="ref-text" title="Text sizes" />
			<Card>
				{#each SIZES as size (size.token)}
					<Row label="{size.px} px">
						<span style:font-size="var({size.token})" style:font-weight={size.weight}
							>{size.label}</span
						>
					</Row>
				{/each}
			</Card>
		</section>
	</div>

	{#if popup}
		<Modal label="Example popup" maxWidth="560px" onClose={() => (popup = false)}>
			{#snippet head()}<ModalHead
					label="Example popup"
					term="engine term"
					tip="What the popup measures."
					onClose={() => (popup = false)}
				/>{/snippet}
			<div class="stack">
				<Field label="Name"><TextField bind:value={title} /></Field>
				<Field label="Sort"><Select options={SORTS} bind:value={sort} /></Field>
			</div>
			{#snippet footStart()}<Button variant="danger">Delete</Button>{/snippet}
			{#snippet foot()}
				<Button onclick={() => (popup = false)}>Cancel</Button>
				<Button variant="primary" onclick={() => (popup = false)}>Save</Button>
			{/snippet}
		</Modal>
	{/if}
	{#if panes}
		<Modal label="Popup with panes" maxWidth="560px" flush onClose={() => (panes = false)}>
			{#snippet head()}<ModalHead
					label="Popup with panes"
					onClose={() => (panes = false)}
				/>{/snippet}
			<div class="canvas">Flush</div>
			{#snippet foot()}<Button onclick={() => (panes = false)}>Cancel</Button>{/snippet}
		</Modal>
	{/if}
	{#if closeup}
		<Modal label="Example picture" bare onClose={() => (closeup = false)}>
			<div class="closeup">
				<div class="frame large"><PosterPlaceholder fill label="Poster" /></div>
				<Button
					icon="x"
					look="overlay"
					size="lg"
					aria-label="Close"
					onclick={() => (closeup = false)}
				/>
			</div>
		</Modal>
	{/if}
	<ConfirmDialog
		open={question !== null}
		title={asking.title}
		message={asking.message}
		confirmLabel={asking.act}
		tone={asking.tone}
		busy={question === 'busy'}
		confirmDisabled={question === 'more' && newName.trim() === ''}
		onConfirm={() => (question = null)}
		onCancel={() => (question = null)}
	>
		{#if question === 'more'}
			<Field label="Name"><TextField bind:value={newName} /></Field>
		{/if}
	</ConfirmDialog>
{:else if asked}
	<Notice message="UI reference: available in developer mode only." />
{:else}
	<Notice tone="loading" message="Loading…" />
{/if}

<style>
	.search {
		width: min(100%, 320px);
	}
	.shell {
		display: grid;
		grid-template-columns: 215px minmax(0, 1fr);
		align-items: start;
		margin: var(--space-12) 0;
		overflow: hidden;
		/* The bar in it stays under the page's own while the page scrolls. */
		isolation: isolate;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		background: var(--ink);
	}
	@media (max-width: 720px) {
		.shell {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	.phone {
		max-width: 320px;
	}
	.narrow {
		width: 220px;
		max-width: 100%;
		margin-bottom: var(--space-12);
	}
	.page {
		max-width: 1100px;
	}
	section {
		display: flex;
		flex-direction: column;
		gap: var(--space-16);
	}
	section + section {
		margin-top: var(--space-24);
	}
	.set {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-8);
	}
	.set.wide {
		gap: var(--space-8) var(--space-24);
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-12);
	}
	.fields {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
		align-items: start;
		gap: var(--space-16);
		padding-bottom: var(--space-12);
	}
	.columns {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
		gap: var(--space-16) var(--space-24);
		padding-bottom: var(--space-12);
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
		gap: var(--space-12);
		padding-bottom: var(--space-12);
	}
	.block {
		padding-bottom: var(--space-12);
	}
	.panel {
		margin: var(--space-12) 0 var(--space-8);
		color: var(--muted);
		font-size: var(--fs-control);
	}
	/* Stands in for artwork: light and dark at once, so an overlay control shows on both. */
	.picture {
		display: inline-flex;
		align-items: center;
		gap: var(--space-8);
		padding: var(--space-12);
		border-radius: var(--radius-sm);
		background: linear-gradient(120deg, var(--teal), var(--ink) 45%, var(--gold));
	}
	.canvas {
		display: grid;
		place-items: center;
		height: 100%;
		background: var(--panel2);
	}
	.second {
		color: var(--muted);
		font-size: var(--fs-note);
	}
	.icons {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
		gap: var(--space-12);
		margin: 0;
		padding: 0 0 var(--space-12);
		list-style: none;
		font-size: var(--fs-note);
	}
	.icons li {
		display: flex;
		align-items: center;
		gap: var(--space-8);
	}
	.closeup {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--space-16);
		height: 100%;
	}
	.posters {
		display: flex;
		gap: var(--space-12);
	}
	.frame {
		position: relative;
		width: 92px;
		aspect-ratio: 2 / 3;
	}
	.thumb {
		width: 60px;
	}
	.narrow {
		width: 118px;
	}
	.frame.large {
		width: 240px;
	}
</style>
