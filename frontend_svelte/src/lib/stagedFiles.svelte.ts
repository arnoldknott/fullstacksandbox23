import type { Action } from '$lib/accessHandler';
import { EntityContainer } from '$lib/entityContainer.svelte';
import type { AccessPolicy, FileExtended, FileResource, Hierarchy } from '$lib/types';

export type StagedFileStatus = 'staged' | 'uploading' | 'processing' | 'error';

/** Address of a stored File's content; the size busts the browser cache after a replacement. */
export const fileContentUrl = ({ id, size }: Pick<FileExtended, 'id' | 'size'>) =>
	`/api/files/${id}/content?v=${size}`;

export type FileUploadOptions = {
	category?: string | null;
	language?: string | null;
	parentId?: string;
	inherit?: boolean;
	label?: string;
	// Stored together with the File, all or nothing; the staged file's `new_` id marks the File:
	accessPolicies?: AccessPolicy[];
	hierarchies?: Hierarchy[];
};

/**
 * A local file waiting for upload, or a stored File whose content can be replaced.
 * Its metadata lives in an entity of the entity container: a pending entity with a `new_` id
 * for a new file, or the stored entity. Pending access policies of a new file are kept
 * there under the same id.
 */
export class StagedFile {
	file = $state<File>();
	progress = $state(0);
	status = $state<StagedFileStatus>('staged');
	error = $state('');
	readonly id: string;
	readonly #container: EntityContainer<FileExtended>;
	#storedName?: string;

	constructor(container: EntityContainer<FileExtended>, id: string, file?: File) {
		this.#container = container;
		this.id = id;
		this.file = file;
	}

	get stored(): FileExtended | undefined {
		return this.#container.entities.find((entity) => entity.id === this.id);
	}

	get entity(): FileExtended | undefined {
		return this.stored ?? this.#container.pendingEntities.find((entity) => entity.id === this.id);
	}

	get name(): string {
		return this.entity?.name ?? '';
	}

	set name(value: string) {
		const entity = this.entity;
		if (entity) entity.name = value;
	}

	/** `null` uses the common category; any string, including an empty one, overrides it. */
	get category(): string | null {
		return this.entity?.category ?? null;
	}

	set category(value: string | null) {
		const entity = this.entity;
		if (entity) entity.category = value;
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
		return fileContentUrl(stored);
	}

	/** A new file follows the common access until it gets pending access policies of its own. */
	get hasOwnAccess(): boolean {
		return this.id in this.#container.accessPolicies;
	}

	accessPolicies(common: AccessPolicy[]): AccessPolicy[] {
		return this.#container.accessPolicies[this.id] ?? common;
	}

	/** Changes the access of one identity; the first change starts from a copy of the common access. */
	share(
		common: AccessPolicy[],
		{ identity_id, public: isPublic }: Pick<AccessPolicy, 'identity_id' | 'public'>,
		action?: Action
	) {
		if (!this.hasOwnAccess) {
			this.#container.accessPolicies[this.id] = common.map((policy) => ({
				...policy,
				resource_id: this.id
			}));
		}
		if (action) {
			this.#container.addPendingAccessPolicy(this.id, { identity_id, action, public: isPublic });
		} else {
			this.#container.removePendingAccessPolicy(this.id, identity_id);
		}
	}

	useCommonAccess() {
		delete this.#container.accessPolicies[this.id];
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
 * Local files staged for upload, each with its own pending File entity in the entity container.
 * With a stored File, the list holds exactly that File
 * and newly added local files replace its content instead of creating new Files.
 */
export class StagedFiles {
	items = $state<StagedFile[]>([]);
	readonly single: boolean;
	readonly #container: EntityContainer<FileExtended>;

	constructor(container = new EntityContainer<FileExtended>(), storedId?: string) {
		this.#container = container;
		this.single = storedId !== undefined;
		if (storedId !== undefined) this.items.push(new StagedFile(container, storedId));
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
		this.#drop(this.items.filter((item) => !item.file || !value.includes(item.file)));
		for (const file of added) {
			const pending = this.#container.createPending({ name: file.name, category: null });
			this.items.push(new StagedFile(this.#container, pending.id, file));
		}
	}

	remove(item: StagedFile) {
		if (this.single) item.discardReplacement();
		else this.#drop([item]);
	}

	clear() {
		if (this.single) this.items[0]?.discardReplacement();
		else this.#drop(this.items);
	}

	/** Removes new files from the list together with their pending entities. */
	#drop(items: StagedFile[]) {
		for (const item of items) this.#container.removePending(item.id);
		this.items = this.items.filter((candidate) => !items.includes(candidate));
	}

	/** Uploads a local file as a new File; returns undefined and records the error on failure. */
	async create(item: StagedFile, options: FileUploadOptions = {}) {
		const file = item.file;
		if (!file) return undefined;
		const asJson = (list?: unknown[]) => (list?.length ? JSON.stringify(list) : undefined);
		const parameters = {
			name: item.name.trim(),
			category: item.category ?? options.category,
			language: options.language,
			'parent-id': options.parentId,
			inherit: options.parentId && options.inherit ? 'true' : undefined,
			label: options.label,
			'submitted-id': item.id,
			'access-policies': asJson(options.accessPolicies),
			hierarchies: asJson(options.hierarchies)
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
			if (!this.single) this.#drop([item]);
			return result;
		} catch (error) {
			item.status = 'error';
			item.error = error instanceof Error ? error.message : `Uploading ${file.name} failed.`;
			return undefined;
		}
	}
}
