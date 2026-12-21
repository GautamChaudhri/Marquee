import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import type { TestInfo } from '@playwright/test';

/** The error Chromium gives a request it aborted because an address on the host changed. */
export const NETWORK_CHANGED = 'net::ERR_NETWORK_CHANGED';

/** Where a failed attempt leaves word for its retry, which may run in another worker. The
 *  output folder is emptied when a run starts, so nothing carries over between runs. */
function noteFile(testInfo: Pick<TestInfo, 'project' | 'testId'>): string {
	return path.join(testInfo.project.outputDir, '.network-changed', testInfo.testId);
}

/** Records that this attempt failed while the browser aborted requests for a network change,
 *  and says so on the test's report. */
export async function noteNetworkChange(
	testInfo: Pick<TestInfo, 'project' | 'testId' | 'annotations'>,
	urls: string[]
): Promise<void> {
	const file = noteFile(testInfo);
	await mkdir(path.dirname(file), { recursive: true });
	await writeFile(file, urls.join('\n'));
	testInfo.annotations.push({
		type: 'network change',
		description: `The browser aborted ${urls.length} request(s) with ${NETWORK_CHANGED} (first: ${urls[0]}): the host's network changed during the test.`
	});
}

/** Whether the attempt before this one failed during a network change. */
export async function hadNetworkChange(
	testInfo: Pick<TestInfo, 'project' | 'testId'>
): Promise<boolean> {
	try {
		await readFile(noteFile(testInfo));
		return true;
	} catch {
		return false;
	}
}
