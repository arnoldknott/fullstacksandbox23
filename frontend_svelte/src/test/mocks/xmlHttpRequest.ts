import { vi } from 'vitest';

type Handler = ((event: ProgressEvent) => void) | null;

/** Stand-in for XMLHttpRequest that lets tests drive upload progress and responses. */
export class MockXMLHttpRequest {
	static instances: MockXMLHttpRequest[] = [];
	method = '';
	url = '';
	headers: Record<string, string> = {};
	body: unknown;
	status = 0;
	responseText = '';
	upload: { onprogress: Handler; onload: Handler } = { onprogress: null, onload: null };
	onload: Handler = null;
	onerror: Handler = null;
	onabort: Handler = null;

	constructor() {
		MockXMLHttpRequest.instances.push(this);
	}

	open(method: string, url: string) {
		this.method = method;
		this.url = url;
	}

	setRequestHeader(name: string, value: string) {
		this.headers[name] = value;
	}

	send(body: unknown) {
		this.body = body;
	}

	progress(loaded: number, total: number) {
		this.upload.onprogress?.({ lengthComputable: true, loaded, total } as ProgressEvent);
	}

	respond(status: number, body: unknown) {
		this.upload.onload?.({} as ProgressEvent);
		this.status = status;
		this.responseText = typeof body === 'string' ? body : JSON.stringify(body);
		this.onload?.({} as ProgressEvent);
	}
}

export const stubXMLHttpRequest = () => {
	MockXMLHttpRequest.instances = [];
	vi.stubGlobal('XMLHttpRequest', MockXMLHttpRequest);
	return MockXMLHttpRequest.instances;
};
