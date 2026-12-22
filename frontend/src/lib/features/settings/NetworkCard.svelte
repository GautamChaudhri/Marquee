<script lang="ts">
	/** The General tab's Network card: an outbound proxy for every request Marquee makes to
	 *  another service. Its values join the tab's Save; the password is write-only (the field
	 *  is empty on open and after a save, and only its last characters are ever shown). Test
	 *  asks TMDB through the proxy the form holds and saves nothing. */
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Card from '#lib/ui/Card.svelte';
	import CardHead from '#lib/ui/CardHead.svelte';
	import Checkbox from '#lib/ui/Checkbox.svelte';
	import Note from '#lib/ui/Note.svelte';
	import Row from '#lib/ui/Row.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import TextField from '#lib/ui/TextField.svelte';
	import {
		ENTRY_WIDTH,
		hostProblem,
		ignoredProblem,
		NUMBER_BOUNDS,
		NUMBER_WIDTH,
		passwordNeeded,
		passwordPlaceholder,
		PROXY_KIND_LINES,
		PROXY_KINDS,
		proxyFingerprint,
		proxyTestBody,
		proxyTestLine,
		proxyValid,
		usernameProblem,
		validNumber,
		type ProxyPasswordForm
	} from './settings.ts';

	let {
		stored,
		form = $bindable(),
		password = $bindable(),
		kept,
		valid = $bindable(true)
	}: {
		stored: AppSettings;
		form: AppSettings;
		password: ProxyPasswordForm;
		/** The stored password: whether there is one, and its last characters ("" while
		 *  developer mode is on). */
		kept: { set: boolean; hint: string };
		valid?: boolean;
	} = $props();

	const hostLine = $derived(
		form.proxy_enabled && form.proxy_host.trim() === ''
			? 'Address: Required'
			: hostProblem(form.proxy_host)
	);
	const portValid = $derived(validNumber('proxy_port', form.proxy_port));
	const userLine = $derived(usernameProblem(form.proxy_username));
	const ignoredLine = $derived(ignoredProblem(form.proxy_ignored));
	/** The list's error ends in the wildcard it is about, which is set in code type. */
	const wildcardLine = $derived(ignoredLine?.endsWith(' *.') ? ignoredLine.slice(0, -2) : null);
	const needsPassword = $derived(passwordNeeded(stored, form, kept.set, password));
	const canTest = $derived(
		form.proxy_host.trim() !== '' &&
			hostProblem(form.proxy_host) === null &&
			portValid &&
			userLine === null &&
			!needsPassword
	);

	$effect(() => {
		valid = proxyValid(form, needsPassword);
	});

	let testing = $state(false);
	let result = $state<{ ok: boolean; detail?: string | null } | null>(null);
	let tested: string | null = null;
	$effect(() => {
		const now = proxyFingerprint(form, password);
		if (tested !== null && now !== tested) {
			tested = null;
			result = null;
		}
	});

	async function test() {
		testing = true;
		const sent = proxyTestBody(form, password);
		const outcome = await call(api.POST('/api/settings/proxy/test', { body: sent }));
		testing = false;
		tested = proxyFingerprint(form, password);
		result = outcome.ok ? outcome.data : { ok: false, detail: outcome.message };
	}
</script>

{#snippet hostErrors()}
	{#if hostLine}<span class="line" data-testid="proxy-host-line">{hostLine}</span>{/if}
	{#if !portValid}
		<span class="line" id="proxy-port-line" data-testid="proxy-port-line">
			Port: Whole number, {NUMBER_BOUNDS.proxy_port.min} to {NUMBER_BOUNDS.proxy_port.max}
		</span>
	{/if}
{/snippet}
{#snippet moved()}
	<span class="warn">Address changed: Enter the password again or remove it.</span>
{/snippet}
{#snippet ignoredFormat()}
	Format: Hosts or IP addresses, comma-separated · Wildcard: <code>*.example.org</code>
{/snippet}
{#snippet wildcardError()}{wildcardLine}<code>*.</code>{/snippet}

<Card labelledby="network" testid="network-card">
	<CardHead title="Network" id="network" />
	<Row label="Use proxy" note="Applies to: TMDB, fanart.tv, Mediux, Radarr, webhook">
		{#snippet end()}
			<Switch
				bind:checked={form.proxy_enabled}
				label={form.proxy_enabled ? 'On' : 'Off'}
				testid="proxy-enabled"
			/>
		{/snippet}
	</Row>

	{#if form.proxy_enabled}
		<Row
			label="Type"
			labelId="proxy-kind-label"
			note={PROXY_KIND_LINES[form.proxy_kind]}
			noteTestid="proxy-kind-line"
		>
			<Segmented
				name="proxy-kind"
				options={PROXY_KINDS}
				bind:value={form.proxy_kind}
				labelledby="proxy-kind-label"
				testid="proxy-kind"
			/>
		</Row>

		<Row label="Address" for="proxy-host" error={hostLine || !portValid ? hostErrors : null}>
			<span class="address">
				<TextField
					inputmode="url"
					spellcheck="false"
					autocomplete="off"
					placeholder="proxy.example.com"
					maxlength={255}
					bind:value={form.proxy_host}
					invalid={hostLine !== null}
					data-testid="proxy-host"
				/>
				<span aria-hidden="true">:</span>
				<TextField
					id="proxy-port"
					type="number"
					min={NUMBER_BOUNDS.proxy_port.min}
					max={NUMBER_BOUNDS.proxy_port.max}
					step="1"
					bind:value={form.proxy_port}
					aria-label="Port"
					invalid={!portValid}
					width={NUMBER_WIDTH}
					data-testid="proxy-port"
				/>
			</span>
		</Row>

		<Row label="Username" for="proxy-username" error={userLine} errorTestid="proxy-username-line">
			<TextField
				spellcheck="false"
				autocomplete="off"
				placeholder="None"
				maxlength={255}
				bind:value={form.proxy_username}
				width={ENTRY_WIDTH}
				data-testid="proxy-username"
			/>
		</Row>

		<Row
			label="Password"
			for="proxy-password"
			note={needsPassword ? moved : null}
			noteTestid="proxy-password-line"
		>
			<TextField
				type="password"
				spellcheck="false"
				autocomplete="new-password"
				placeholder={passwordPlaceholder(kept)}
				maxlength={512}
				disabled={password.remove}
				bind:value={password.typed}
				width={ENTRY_WIDTH}
				data-testid="proxy-password"
			/>
			{#if kept.set}
				<div>
					<Checkbox
						bind:checked={password.remove}
						label="Remove stored password"
						testid="proxy-remove-password"
					/>
				</div>
			{/if}
		</Row>

		<Row
			label="Bypass for other addresses"
			for="proxy-ignored"
			note={ignoredLine === null ? ignoredFormat : null}
			noteTestid="proxy-ignored-line"
			error={wildcardLine === null ? ignoredLine : wildcardError}
			errorTestid="proxy-ignored-line"
		>
			<TextField
				spellcheck="false"
				autocomplete="off"
				placeholder="radarr.example.com, *.example.org"
				maxlength={2000}
				bind:value={form.proxy_ignored}
				width={ENTRY_WIDTH}
				data-testid="proxy-ignored"
			/>
		</Row>

		<Row
			label="Bypass for local addresses"
			note="Covers: This machine, local network, and Tailscale, by address or local name"
		>
			{#snippet end()}
				<Switch
					bind:checked={form.proxy_bypass_local}
					label={form.proxy_bypass_local ? 'On' : 'Off'}
					testid="proxy-bypass-local"
				/>
			{/snippet}
		</Row>

		<Row label="Test">
			<Note live tone={result ? (result.ok ? 'good' : 'bad') : 'muted'} testid="proxy-test-result"
				>{result
					? proxyTestLine(result)
					: 'Target: TMDB · Uses the values above without saving'}</Note
			>
			{#snippet end()}
				<Button busy={testing} disabled={!canTest} onclick={test} data-testid="proxy-test"
					>Test</Button
				>
			{/snippet}
		</Row>
	{/if}
</Card>

<style>
	.address {
		display: flex;
		align-items: center;
		gap: var(--space-6);
		width: min(100%, 420px);
		color: var(--muted);
	}
	.address > :global(input[type='number']) {
		flex: none;
	}
	.line {
		display: block;
	}
	.warn {
		color: var(--warn-copy);
	}
</style>
