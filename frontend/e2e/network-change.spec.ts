import { expect, test } from './fixtures';
import { hadNetworkChange, NETWORK_CHANGED, noteNetworkChange } from './network-change';

test('a request aborted for another reason is not a network change', async ({
	page,
	networkChanges
}) => {
	await page.route('**/__nothing', (route) => route.abort('connectionreset'));
	await page.goto('/signin');
	const failed = await page.evaluate(async () => {
		try {
			await fetch('/__nothing');
			return false;
		} catch {
			return true;
		}
	});
	expect(failed).toBe(true);
	expect(networkChanges).toEqual([]);
});

test("a failed attempt's note reaches its retry, and says what happened", async ({
	baseURL
}, testInfo) => {
	expect(baseURL).toBeTruthy();
	const attempt = {
		project: { ...testInfo.project, outputDir: testInfo.outputPath('notes') },
		testId: 'some-test',
		annotations: [] as { type: string; description?: string }[]
	};
	expect(await hadNetworkChange(attempt)).toBe(false);
	await noteNetworkChange(attempt, ['http://127.0.0.1/_app/a.js', 'http://127.0.0.1/_app/b.js']);
	expect(await hadNetworkChange(attempt)).toBe(true);
	expect(await hadNetworkChange({ ...attempt, testId: 'another-test' })).toBe(false);
	expect(attempt.annotations).toEqual([
		{
			type: 'network change',
			description: `The browser aborted 2 request(s) with ${NETWORK_CHANGED} (first: http://127.0.0.1/_app/a.js): the host's network changed during the test.`
		}
	]);
});
