import { describe, expect, test, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));

vi.mock('$lib/server/apis/backendApi', () => ({
	backendAPI: { get: mocks.get, put: mocks.put }
}));

import { GET, PUT } from './+server';

const fileId = '123e4567-e89b-12d3-a456-426614174000';

describe('File content proxy', () => {
	test('rejects invalid identifiers without calling the backend', async () => {
		const request = new Request('http://localhost/api/files/not-a-uuid/content');
		const response = await GET({
			params: { fileId: 'not-a-uuid' },
			request,
			locals: { sessionData: null }
		} as never);

		expect(response.status).toBe(400);
		expect(mocks.get).not.toHaveBeenCalled();
	});

	test('forwards range headers and identifies the caller by session', async () => {
		mocks.get.mockResolvedValue(new Response('partial bytes', { status: 206 }));
		const request = new Request(`http://localhost/api/files/${fileId}/content`, {
			headers: {
				Range: 'bytes=1-3',
				'If-Range': '"version"',
				'If-None-Match': '"version"',
				Cookie: 'session_id=not-forwarded'
			}
		});

		const response = await GET({
			params: { fileId },
			request,
			locals: { sessionData: { sessionId: 'session-2' } }
		} as never);

		expect(response.status).toBe(206);
		expect(mocks.get).toHaveBeenCalledOnce();
		const [sessionId, path, scopes, options, headers] = mocks.get.mock.calls[0];
		expect(sessionId).toBe('session-2');
		expect(path).toBe(`/file/${fileId}/content`);
		expect(scopes).toBeUndefined();
		expect(options.signal).toBe(request.signal);
		expect(headers.get('range')).toBe('bytes=1-3');
		expect(headers.get('if-range')).toBe('"version"');
		expect(headers.get('if-none-match')).toBe('"version"');
		expect(headers.get('cookie')).toBeNull();
	});

	test('streams replacements through the backend proxy', async () => {
		mocks.put.mockResolvedValue(new Response('{}', { status: 200 }));
		const request = new Request(`http://localhost/api/files/${fileId}/content`, {
			method: 'PUT',
			headers: { 'content-type': 'application/octet-stream' },
			body: new ReadableStream<Uint8Array>({
				start(controller) {
					controller.enqueue(new Uint8Array([4, 5, 6]));
					controller.close();
				}
			}),
			duplex: 'half'
		} as RequestInit & { duplex: 'half' });

		const response = await PUT({
			params: { fileId },
			request,
			locals: { sessionData: { sessionId: 'session-2' } }
		} as never);

		expect(response.status).toBe(200);
		expect(mocks.put).toHaveBeenCalledOnce();
		const [sessionId, path, body, scopes, options, headers] = mocks.put.mock.calls[0];
		expect(sessionId).toBe('session-2');
		expect(path).toBe(`/file/${fileId}/content`);
		expect(body).toBe(request.body);
		expect(scopes).toBeUndefined();
		expect(options.signal).toBe(request.signal);
		expect(headers.get('content-type')).toBe('application/octet-stream');
	});
});
