import { backendAPI } from '$lib/server/apis/backendApi';

import type { RequestHandler } from './$types';

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const downloadRequestHeaders = ['range', 'if-range', 'if-none-match'];

function isValidFileId(fileId: string): boolean {
	return uuidPattern.test(fileId);
}

export const GET: RequestHandler = async ({ params, request, locals }) => {
	if (!isValidFileId(params.fileId)) return new Response('Invalid file id', { status: 400 });

	const headers = new Headers();
	for (const name of downloadRequestHeaders) {
		const value = request.headers.get(name);
		if (value) headers.set(name, value);
	}

	return backendAPI.get(
		locals.sessionData?.sessionId ?? null,
		`/file/${params.fileId}/content`,
		undefined,
		{ signal: request.signal },
		headers
	);
};

export const PUT: RequestHandler = async ({ params, request, locals }) => {
	if (!isValidFileId(params.fileId)) return new Response('Invalid file id', { status: 400 });

	const headers = new Headers();
	const contentType = request.headers.get('content-type');
	if (contentType) headers.set('content-type', contentType);

	return backendAPI.put(
		locals.sessionData?.sessionId ?? null,
		`/file/${params.fileId}/content`,
		request.body ?? new Uint8Array(),
		undefined,
		{ signal: request.signal },
		headers
	);
};
