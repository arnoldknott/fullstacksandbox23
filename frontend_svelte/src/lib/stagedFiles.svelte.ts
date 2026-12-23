import type { FileExtended, FileResource } from '$lib/types';

export type StagedFileStatus = 'staged' | 'uploading' | 'processing' | 'error';

export type FileUploadOptions = {
	category?: string | null;
	language?: string | null;
	parentId?: string;
	inherit?: boolean;
	label?: string;
};

/**
 * A local file waiting for upload, or a stored File whose content can be replaced.
 * For stored Files, `name` reads and writes the entity's name.
 */
export class StagedFile {
	file = $state<File>();
	/** `null` uses the shared category; any string, including an empty one, overrides it. */
	category = $state<string | null>(null);
	progress = $state(0);
	status = $state<StagedFileStatus>('staged');
	error = $state('');
	#name = $state('');
	#storedName?: string;
	readonly #stored?: () => FileExtended | undefined;

	constructor(source: File | (() => FileExtended | undefined)) {
		if (source instanceof File) {
			this.file = source;
			this.#name = source.name;
		} else {
			this.#stored = source;
		}
	}

	get stored(): FileExtended | undefined {
		return this.#stored?.();
	}

	get name(): string {
		const stored = this.stored;
		return stored ? stored.name : this.#name;
	}

	set name(value: string) {
		const stored = this.stored;
		if (stored) stored.name = value;
		else this.#name = value;
	}

	get mediaType(): string {
		return this.file ? this.file.type : (this.stored?.media_type ?? '');
	}

	get size(): number {
		return this.file ? this.file.size : (this.stored?.size ?? 0);
	}

	/** Address of the stored content, as long as no local replacement is staged. */
	get contentUrl(): string | undefined {
		const stored = this.stored;
		if (this.file || !stored) return undefined;
		return `/api/files/${stored.id}/content?v=${stored.size}`;
	}

	/** Stages a local replacement for a stored File and adopts its name. */
	replaceWith(file: File) {
		if (this.#storedName === undefined) this.#storedName = this.name;
		this.file = file;
		this.name = file.name;
		this.status = 'staged';
		this.error = '';
	}

	/** Discards a staged replacement and restores the stored name. */
	discardReplacement() {
		this.file = undefined;
		if (this.#storedName !== undefined) this.name = this.#storedName;
		this.#storedName = undefined;
		this.status = 'staged';
		this.error = '';
	}

	/** Marks a replacement as stored, keeping the current name. */
	replacementStored() {
		this.file = undefined;
		this.#storedName = undefined;
		this.status = 'staged';
		this.progress = 0;
	}
}

const errorDetail = (request: XMLHttpRequest) => {
	try {
		const detail = JSON.parse(request.responseText)?.detail;
		if (typeof detail === 'string') return detail;
	} catch {
		// Non-JSON error bodies fall through to the generic message.
	}
	return request.responseText || `Upload failed with status ${request.status}.`;
};

/**
 * XMLHttpRequest is the only browser request interface that reports upload progress.
 */
const send = (method: 'POST' | 'PUT', url: string, item: StagedFile, file: File) =>
	new Promise<FileResource>((resolve, reject) => {
		const request = new XMLHttpRequest();
		request.open(method, url);
		if (file.type) request.setRequestHeader('Content-Type', file.type);
		request.upload.onprogress = (event) => {
			if (event.lengthComputable && event.total > 0) item.progress = event.loaded / event.total;
		};
		request.upload.onload = () => {
			item.progress = 1;
			item.status = 'processing';
		};
		request.onload = () => {
			if (request.status >= 200 && request.status < 300) {
				resolve(JSON.parse(request.responseText) as FileResource);
			} else {
				reject(new Error(errorDetail(request)));
			}
		};
		request.onerror = () => reject(new Error('Network error during upload.'));
		request.onabort = () => reject(new Error('Upload was cancelled.'));
		request.send(file);
	});

/**
 * Local files staged for upload. With a stored File, the list holds exactly that File
 * and newly added local files replace its content instead of creating new Files.
 */
export class StagedFiles {
	items = $state<StagedFile[]>([]);
	readonly single: boolean;

	constructor(stored?: () => FileExtended | undefined) {
		this.single = stored !== undefined;
		if (stored) this.items.push(new StagedFile(stored));
	}

	/** Local files, for binding to drop zones and capture components. */
	get files(): File[] {
		return this.items.flatMap((item) => (item.file ? [item.file] : []));
	}

	set files(value: File[]) {
		const current = this.files;
		const added = value.filter((file) => !current.includes(file));
		if (this.single) {
			const [item] = this.items;
			const latest = added.at(-1);
			if (latest) item.replaceWith(latest);
			else if (item.file && !value.includes(item.file)) item.discardReplacement();
			return;
		}
		this.items = [
			...this.items.filter((item) => item.file && value.includes(item.file)),
			...added.map((file) => new StagedFile(file))
		];
	}

	remove(item: StagedFile) {
		if (this.single) item.discardReplacement();
		else this.items = this.items.filter((candidate) => candidate !== item);
	}

	clear() {
		if (this.single) this.items[0]?.discardReplacement();
		else this.items = [];
	}

	/** Uploads a local file as a new File; returns undefined and records the error on failure. */
	async create(item: StagedFile, options: FileUploadOptions = {}) {
		const file = item.file;
		if (!file) return undefined;
		const parameters = {
			name: item.name.trim(),
			category: item.category ?? options.category,
			language: options.language,
			'parent-id': options.parentId,
			inherit: options.parentId && options.inherit ? 'true' : undefined,
			label: options.label
		};
		const query = Object.entries(parameters)
			.filter((entry): entry is [string, string] => Boolean(entry[1]))
			.map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
			.join('&');
		return this.#transfer(item, file, () => send('POST', `/api/files?${query}`, item, file));
	}

	/** Replaces the content of the stored File with its staged local file. */
	async replace(item: StagedFile) {
		const stored = item.stored;
		if (!item.file || !stored) return undefined;
		const file = item.file;
		const result = await this.#transfer(item, file, () =>
			send('PUT', `/api/files/${stored.id}/content`, item, file)
		);
		if (result) item.replacementStored();
		return result;
	}

	async #transfer(item: StagedFile, file: File, request: () => Promise<FileResource>) {
		item.status = 'uploading';
		item.progress = 0;
		item.error = '';
		try {
			const result = await request();
			if (!this.single) this.items = this.items.filter((candidate) => candidate !== item);
			return result;
		} catch (error) {
			item.status = 'error';
			item.error = error instanceof Error ? error.message : `Uploading ${file.name} failed.`;
			return undefined;
		}
	}
}
