import '@testing-library/jest-dom/vitest';

import { WebSocket } from 'ws';
globalThis.WebSocket = WebSocket;

// jsdom lacks matchMedia, which svelte/motion queries on import (prefers-reduced-motion):
window.matchMedia ??= (query) => ({
	matches: false,
	media: query,
	onchange: null,
	addEventListener: () => {},
	removeEventListener: () => {},
	addListener: () => {},
	removeListener: () => {},
	dispatchEvent: () => false
});
