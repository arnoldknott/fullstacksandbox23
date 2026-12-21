import { describe, expect, test, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock('$lib/server/apis/backendApi', () => ({
	backendAPI: { post: mocks.post }
}));

import { POST } from './+server';

describe('File upload proxy', () => {
	test('requires a display name', async () => {
		const request = new Request('http://localhost/api/files', { method: 'POST' });
		const response = await POST({
			url: new URL(request.url),
			request,
			locals: { sessionData: null }
		} as never);

		expect(response.status).toBe(400);
		expect(mocks.post).not.toHaveBeenCalled();
	});

	test('streams bytes through the current session and forwards only File parameters', async () => {
		mocks.post.mockResolvedValue(new Response('{}', { status: 201 }));
		const request = new Request(
			'http://localhost/api/files?name=photo.jpg&parent-id=parent-1&label=photo&public=true',
			{
				method: 'POST',
				headers: { 'content-type': 'image/jpeg' },
				body: new ReadableStream<Uint8Array>({
					start(controller) {
						controller.enqueue(new Uint8Array([1, 2, 3]));
						controller.close();
					}
				}),
				duplex: 'half'
			} as RequestInit & { duplex: 'half' }
		);

		const response = await POST({
			url: new URL(request.url),
			request,
			locals: { sessionData: { sessionId: 'session-1' } }
		} as never);

		expect(response.status).toBe(201);
		expect(mocks.post).toHaveBeenCalledOnce();
		const [sessionId, path, body, scopes, options, headers] = mocks.post.mock.calls[0];
		expect(sessionId).toBe('session-1');
		expect(path).toBe('/file?name=photo.jpg&parent-id=parent-1&label=photo');
		expect(body).toBe(request.body);
		expect(scopes).toBeUndefined();
		expect(options.signal).toBe(request.signal);
		expect(headers.get('content-type')).toBe('image/jpeg');
	});
});
