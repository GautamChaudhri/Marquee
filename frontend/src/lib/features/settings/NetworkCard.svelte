<script lang="ts">
	/** The General tab's Network card: an outbound proxy for every request Marquee makes to
	 *  another service. Its values join the tab's Save; the password is write-only (the field
	 *  is empty on open and after a save, and only its last characters are ever shown). Test
	 *  asks TMDB through the proxy the form holds and saves nothing. */
	import { api, call } from '#lib/api/client.ts';
	import type { AppSettings } from '#lib/api/types.ts';
	import Button from '#lib/ui/Button.svelte';
	import Segmented from '#lib/ui/Segmented.svelte';
	import Switch from '#lib/ui/Switch.svelte';
	import {
		hostProblem,
		ignoredProblem,
		NUMBER_BOUNDS,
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
	import './settings-rows.css';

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
			? 'Required while the proxy is on.'
			: hostProblem(form.proxy_host)
	);
	const portValid = $derived(validNumber('proxy_port', form.proxy_port));
	const userLine = $derived(usernameProblem(form.proxy_username));
	const ignoredLine = $derived(ignoredProblem(form.proxy_ignored));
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

<section class="st-card" aria-labelledby="network" data-testid="network-card">
	<div class="st-head"><h2 id="network">Network</h2></div>
	<div class="st-row">
		<span class="st-label" id="proxy-label">Use proxy</span>
		<span class="st-note">
			Requests to TMDB, fanart.tv, Mediux, Radarr, and the webhook go through it.
		</span>
		<span class="st-end">
			<Switch
				bind:checked={form.proxy_enabled}
				label={form.proxy_enabled ? 'On' : 'Off'}
				testid="proxy-enabled"
			/>
		</span>
	</div>

	{#if form.proxy_enabled}
		<div class="st-row">
			<span class="st-label" id="proxy-kind-label">Type</span>
			<div class="st-value">
				<Segmented
					name="proxy-kind"
					options={PROXY_KINDS}
					bind:value={form.proxy_kind}
					labelledby="proxy-kind-label"
					testid="proxy-kind"
				/>
				<p class="st-note line" data-testid="proxy-kind-line">
					{PROXY_KIND_LINES[form.proxy_kind]}
				</p>
			</div>
			<span></span>
		</div>

		<div class="st-row">
			<label class="st-label" for="proxy-host">Address</label>
			<div class="st-value">
				<span class="address">
					<input
						id="proxy-host"
						class="control entry"
						type="text"
						inputmode="url"
						spellcheck="false"
						autocomplete="off"
						placeholder="proxy.example.com"
						maxlength="255"
						bind:value={form.proxy_host}
						aria-invalid={hostLine !== null}
						aria-describedby={hostLine ? 'proxy-host-line' : undefined}
						data-testid="proxy-host"
					/>
					<span class="colon" aria-hidden="true">:</span>
					<input
						id="proxy-port"
						class="control st-number"
						type="number"
						min={NUMBER_BOUNDS.proxy_port.min}
						max={NUMBER_BOUNDS.proxy_port.max}
						step="1"
						bind:value={form.proxy_port}
						aria-label="Port"
						aria-invalid={!portValid}
						aria-describedby={portValid ? undefined : 'proxy-port-line'}
						data-testid="proxy-port"
					/>
				</span>
				{#if hostLine}
					<p class="st-note bad line" id="proxy-host-line" data-testid="proxy-host-line">
						{hostLine}
					</p>
				{/if}
				{#if !portValid}
					<p class="st-note bad line" id="proxy-port-line" data-testid="proxy-port-line">
						Port: a whole number from {NUMBER_BOUNDS.proxy_port.min} to {NUMBER_BOUNDS.proxy_port
							.max}.
					</p>
				{/if}
			</div>
			<span></span>
		</div>

		<div class="st-row">
			<label class="st-label" for="proxy-username">Username</label>
			<div class="st-value">
				<input
					id="proxy-username"
					class="control entry"
					type="text"
					spellcheck="false"
					autocomplete="off"
					placeholder="None"
					maxlength="255"
					bind:value={form.proxy_username}
					aria-invalid={userLine !== null}
					data-testid="proxy-username"
				/>
				{#if userLine}
					<p class="st-note bad line" data-testid="proxy-username-line">{userLine}</p>
				{/if}
			</div>
			<span></span>
		</div>

		<div class="st-row">
			<label class="st-label" for="proxy-password">Password</label>
			<div class="st-value">
				<input
					id="proxy-password"
					class="control entry"
					type="password"
					spellcheck="false"
					autocomplete="new-password"
					placeholder={passwordPlaceholder(kept)}
					maxlength="512"
					disabled={password.remove}
					bind:value={password.typed}
					aria-describedby={needsPassword ? 'proxy-password-line' : undefined}
					data-testid="proxy-password"
				/>
				{#if needsPassword}
					<p class="st-note warn line" id="proxy-password-line" data-testid="proxy-password-line">
						Proxy address changed: enter the password again, or remove it.
					</p>
				{/if}
				{#if kept.set}
					<label class="check">
						<input
							type="checkbox"
							bind:checked={password.remove}
							data-testid="proxy-remove-password"
						/>
						Remove the stored password
					</label>
				{/if}
			</div>
			<span></span>
		</div>

		<div class="st-row">
			<label class="st-label" for="proxy-ignored">Ignored addresses</label>
			<div class="st-value">
				<input
					id="proxy-ignored"
					class="control entry wide"
					type="text"
					spellcheck="false"
					autocomplete="off"
					placeholder="radarr.example.com, *.example.org"
					maxlength="2000"
					bind:value={form.proxy_ignored}
					aria-invalid={ignoredLine !== null}
					aria-describedby="proxy-ignored-line"
					data-testid="proxy-ignored"
				/>
				<p
					class="st-note line"
					class:bad={ignoredLine !== null}
					id="proxy-ignored-line"
					data-testid="proxy-ignored-line"
				>
					{ignoredLine ??
						'Hosts or IP addresses, separated by commas; *.example.org covers every name under it. These go direct.'}
				</p>
			</div>
			<span></span>
		</div>

		<div class="st-row">
			<span class="st-label" id="proxy-local-label">Bypass for local addresses</span>
			<span class="st-note">
				This machine, the local network, and Tailscale addresses go direct, by address or local
				name.
			</span>
			<span class="st-end">
				<Switch
					bind:checked={form.proxy_bypass_local}
					label={form.proxy_bypass_local ? 'On' : 'Off'}
					testid="proxy-bypass-local"
				/>
			</span>
		</div>

		<div class="st-row">
			<span class="st-label">Test</span>
			<span class="st-value" role="status" aria-live="polite" data-testid="proxy-test-result">
				{#if result}
					<span class:good={result.ok} class:bad={!result.ok}>{proxyTestLine(result)}</span>
				{:else}
					<span class="st-note">Asks TMDB through the proxy in the form. Saves nothing.</span>
				{/if}
			</span>
			<span class="st-end">
				<Button busy={testing} disabled={!canTest} onclick={test} data-testid="proxy-test"
					>Test</Button
				>
			</span>
		</div>
	{/if}
</section>

<style>
	.line {
		margin: 8px 0 0;
	}
	.entry {
		width: min(100%, 320px);
	}
	.address {
		display: flex;
		align-items: center;
		gap: 6px;
		max-width: 420px;
	}
	.address .entry {
		flex: 1;
		min-width: 0;
	}
	.address .st-number {
		flex: none;
		width: 90px;
	}
	.colon {
		color: var(--muted);
	}
	.entry.wide {
		width: min(100%, 520px);
	}
	.entry[aria-invalid='true'] {
		border-color: var(--bad);
	}
	.warn {
		color: var(--warn-copy);
	}
	.good {
		color: var(--good);
	}
	.bad {
		color: var(--bad);
	}
	.check {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-top: 8px;
		font-size: 13px;
		color: var(--text);
	}
	.check input {
		margin: 0;
	}
</style>
