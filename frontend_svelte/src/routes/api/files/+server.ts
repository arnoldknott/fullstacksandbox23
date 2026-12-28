import { backendAPI } from '$lib/server/apis/backendApi';

import type { RequestHandler } from './$types';

const createQueryParameters = [
	'name',
	'parent-id',
	'label',
	'inherit',
	'category',
	'language',
	'submitted-id',
	'access-policies',
	'hierarchies'
];

export const POST: RequestHandler = async ({ url, request, locals }) => {
	const query = new URLSearchParams();
	for (const name of createQueryParameters) {
		const values = url.searchParams.getAll(name);
		if (values.length > 1) return new Response('Duplicate query parameter', { status: 400 });
		if (values.length === 1) query.set(name, values[0]);
	}
	if (!query.has('name') || !query.get('name')?.trim()) {
		return new Response('A file name is required', { status: 400 });
	}

	const headers = new Headers();
	const contentType = request.headers.get('content-type');
	if (contentType) headers.set('content-type', contentType);
	const path = `/file?${query.toString()}`;
	const response = await backendAPI.post(
		locals.sessionData?.sessionId ?? null,
		path,
		request.body ?? new Uint8Array(),
		undefined,
		{ signal: request.signal },
		headers
	);
	return response;
};
