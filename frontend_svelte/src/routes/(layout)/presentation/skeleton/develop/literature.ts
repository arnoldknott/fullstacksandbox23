import type { PresentationExtended, Text } from '$lib/types';

export const literatureLabel = 'literature';
/** Name of the linked selection holding the direct children of the literature Text. */
export const literatureEntriesSelection = 'literatureEntries';
export const literatureCategories = ['book', 'spotify'] as const;
export type LiteratureCategory = (typeof literatureCategories)[number];

const bookFields = ['title', 'author', 'link', 'image', 'alt'] as const;
export type BookMetadata = Record<(typeof bookFields)[number], string>;
export type SpotifyMetadata = { link: string };
export type LiteratureMetadata = BookMetadata | SpotifyMetadata;

export const isLiteratureCategory = (value: unknown): value is LiteratureCategory =>
	literatureCategories.includes(value as LiteratureCategory);

/** The Text linked to the presentation with the `literature` label; edges to other entity types are ignored. */
export const findLiteratureText = (presentation: PresentationExtended): Text | undefined => {
	const textIds = new Set(presentation.text_children?.map((text) => text.id));
	const edge = presentation.hierarchies?.find(
		(hierarchy) =>
			hierarchy.parent_id === presentation.id &&
			hierarchy.label === literatureLabel &&
			textIds.has(hierarchy.child_id)
	);
	return presentation.text_children?.find((text) => text.id === edge?.child_id);
};

const isHttpUrl = (value: string): boolean => {
	try {
		return ['http:', 'https:'].includes(new URL(value).protocol);
	} catch {
		return false;
	}
};

const spotifyPath =
	/^\/(?:intl-[a-z-]+\/)?(?:embed\/)?(track|episode|show|album|playlist|artist)\/([A-Za-z0-9]+)\/?$/;

/** Accepts Spotify share and embed links and returns the embed link, or `undefined` for anything else. */
export const getSpotifyEmbedUrl = (link: string): string | undefined => {
	try {
		const url = new URL(link);
		const match =
			url.protocol === 'https:' && url.hostname === 'open.spotify.com'
				? spotifyPath.exec(url.pathname)
				: null;
		return match
			? `https://open.spotify.com/embed/${match[1]}/${match[2]}${url.search}`
			: undefined;
	} catch {
		return undefined;
	}
};

/** Returns the trimmed book fields only (dropping e.g. legacy `id`s), or an error message. */
const validateBook = (value: unknown): BookMetadata | string => {
	if (typeof value !== 'object' || value === null || Array.isArray(value)) {
		return 'must be an object';
	}
	const record = value as Record<string, unknown>;
	const missing = bookFields.filter((field) => typeof record[field] !== 'string');
	if (missing.length) return `needs text values for: ${missing.join(', ')}`;
	const metadata = Object.fromEntries(
		bookFields.map((field) => [field, (record[field] as string).trim()])
	) as BookMetadata;
	if (!metadata.title) return 'needs a title';
	if (!isHttpUrl(metadata.link)) return 'link must be an http(s) URL';
	if (metadata.image && metadata.image !== '#' && !isHttpUrl(metadata.image)) {
		return 'image must be an http(s) URL, "#" or empty';
	}
	return metadata;
};

/** Accepts a pasted link or a stored `{ link }` and returns the link normalized to its embed form. */
const validateSpotify = (value: unknown): SpotifyMetadata | string => {
	const link =
		typeof value === 'object' && value !== null ? (value as Record<string, unknown>).link : value;
	const embedUrl = typeof link === 'string' ? getSpotifyEmbedUrl(link.trim()) : undefined;
	return embedUrl
		? { link: embedUrl }
		: 'must be an https://open.spotify.com link to a track, episode, show, album, playlist or artist';
};

export function validateLiteratureMetadata(value: unknown, category: 'book'): BookMetadata | string;
export function validateLiteratureMetadata(
	value: unknown,
	category: 'spotify'
): SpotifyMetadata | string;
export function validateLiteratureMetadata(
	value: unknown,
	category: LiteratureCategory
): LiteratureMetadata | string;
export function validateLiteratureMetadata(value: unknown, category: LiteratureCategory) {
	return category === 'book' ? validateBook(value) : validateSpotify(value);
}

export function parseLiteratureContent(content: string, category: 'book'): BookMetadata | undefined;
export function parseLiteratureContent(
	content: string,
	category: 'spotify'
): SpotifyMetadata | undefined;
export function parseLiteratureContent(
	content: string,
	category: LiteratureCategory
): LiteratureMetadata | undefined;
export function parseLiteratureContent(content: string, category: LiteratureCategory) {
	try {
		const metadata = validateLiteratureMetadata(JSON.parse(content), category);
		return typeof metadata === 'string' ? undefined : metadata;
	} catch {
		return undefined;
	}
}
