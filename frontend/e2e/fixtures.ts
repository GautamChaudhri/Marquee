import { expect, test as base } from '@playwright/test';
import { hadNetworkChange, NETWORK_CHANGED, noteNetworkChange } from './network-change';

/** Every end-to-end test fails if the browser reports a Content-Security-Policy violation
 *  on any page it opened: a policy that is too tight blocks a script or a style silently,
 *  and the page can still look right. The violations are collected from the page itself
 *  (the `securitypolicyviolation` event, registered before any page script runs) and from
 *  the console, where the browser reports each one too. */
export const test = base.extend<{ cspViolations: string[]; networkChanges: string[] }>({
	/** A test is retried (`retries` in the config) only when its first attempt failed while
	 *  the browser aborted a request because the host's network changed. Chromium aborts
	 *  every request in flight, to 127.0.0.1 as well, when an interface's address changes,
	 *  and some hosts change one on a timer (WSL's mirrored `loopback0` re-adds its IPv6
	 *  address every 45 s). A failure for any other reason is not retried: its retry fails at
	 *  once, saying so. In CI every failure is retried once, as before. */
	networkChanges: [
		async ({ context }, use, testInfo) => {
			if (testInfo.retry > 0 && !process.env.CI && !(await hadNetworkChange(testInfo))) {
				throw new Error(
					'Not retried: the attempt before failed for a reason other than a network change.'
				);
			}
			const aborted: string[] = [];
			context.on('requestfailed', (request) => {
				if (request.failure()?.errorText === NETWORK_CHANGED) aborted.push(request.url());
			});
			await use(aborted);
			if (testInfo.status !== testInfo.expectedStatus && aborted.length > 0) {
				await noteNetworkChange(testInfo, aborted);
			}
		},
		{ auto: true }
	],

	cspViolations: [
		async ({ page }, use) => {
			const violations: string[] = [];
			await page.exposeFunction('__marqueeCspViolation', (line: string) => {
				violations.push(line);
			});
			await page.addInitScript(() => {
				document.addEventListener('securitypolicyviolation', (event) => {
					const report = (window as unknown as Record<string, (line: string) => void>)
						.__marqueeCspViolation;
					report?.(
						`${event.violatedDirective} blocked ${event.blockedURI || 'inline'} on ${location.pathname}`
					);
				});
			});
			page.on('console', (message) => {
				if (message.text().includes('Content Security Policy')) {
					violations.push(`console: ${message.text()}`);
				}
			});
			await use(violations);
			expect(violations, 'Content-Security-Policy violations').toEqual([]);
		},
		{ auto: true }
	]
});

export { expect };
