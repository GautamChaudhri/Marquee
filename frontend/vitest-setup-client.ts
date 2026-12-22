// Registers `@testing-library/jest-dom` matchers (`toBeInTheDocument`,
// `toHaveTextContent`, ...) on Vitest's `expect` and installs Testing Library's
// automatic component cleanup between tests. Loaded by the `client` project.
import '@testing-library/jest-dom/vitest';

// Node has web storage of its own since version 25, and its `localStorage` is undefined
// unless Node is started with a file for it. Vitest does not put jsdom's in the place of a
// global that is already there, so the tests take the storage of the page they run in here,
// as a browser gives it.
const page = (globalThis as unknown as { jsdom: { window: Window } }).jsdom.window;
for (const name of ['localStorage', 'sessionStorage'] as const) {
	Object.defineProperty(globalThis, name, { configurable: true, value: page[name] });
}
