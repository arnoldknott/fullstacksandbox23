import { error, fail } from '@sveltejs/kit';
import JSON5 from 'json5';

import { Action } from '$lib/accessHandler';
import { IdentityProvider } from '$lib/identityProvider';
import { backendAPI } from '$lib/server/apis/backendApi';
import type { PresentationExtended, Session, TextExtended } from '$lib/types';

import {
	type BookMetadata,
	findLiteratureText,
	isLiteratureCategory,
	type LiteratureMetadata,
	parseLiteratureContent,
	validateLiteratureMetadata
} from '../literature';
import type { Actions, PageServerLoad } from './$types';

const loadLiterature = async (url: URL) => {
	const presentationUrl = url.pathname.replace(/\/inputs\/?$/, '');
	const presentationPath = presentationUrl.split('/presentation/')[1];
	const response = await backendAPI.get(
		null,
		'/presentation/path/' + presentationPath + '?hierarchies=true'
	);
	if (!response.ok) error(response.status, 'Presentation could not be loaded');
	const presentation = (await response.json()) as PresentationExtended;
	return { presentationUrl, literatureText: findLiteratureText(presentation) };
};

// Spotify share links carry a per-share `si` parameter, so only the embed path identifies the item.
const duplicateKey = (entry?: LiteratureMetadata) =>
	entry && ('title' in entry ? entry.link : entry.link.split('?')[0]);

type ImportFailure = { error: string; problems: string[]; created?: number; skipped?: number };
const failure = (status: number, error: string, details: Partial<ImportFailure> = {}) =>
	fail(status, { problems: [], ...details, error } as ImportFailure);

// locals.sessionData is undefined for visitors without a session.
const isMicrosoftSession = (session: Session | undefined): session is Session =>
	Boolean(session?.loggedIn && session.sessionOwnerProvider === IdentityProvider.MICROSOFT);

const loadExistingEntries = async (sessionId: string, parentId: string) => {
	const { entities } = await backendAPI.getSnapshot<TextExtended>(
		sessionId,
		`/text/snapshot?parent-id=${encodeURIComponent(parentId)}`
	);
	return entities.flatMap((text) => {
		const link = text.hierarchies?.find(
			(hierarchy) => hierarchy.parent_id === parentId && hierarchy.child_id === text.id
		);
		return link ? [{ text, order: link.order ?? 0 }] : [];
	});
};

export const load = (async ({ url, locals }) => {
	const presentation = await loadLiterature(url);
	const session = locals.sessionData;
	if (!isMicrosoftSession(session)) return { ...presentation, microsoftSession: false };
	if (!presentation.literatureText) return { ...presentation, microsoftSession: true };

	const entries = await loadExistingEntries(session.sessionId, presentation.literatureText.id);
	const existing = { book: [] as BookMetadata[], spotify: [] as string[] };
	const invalid = { book: 0, spotify: 0 };
	for (const { text } of entries.sort((a, b) => a.order - b.order)) {
		if (text.category === 'book') {
			const book = parseLiteratureContent(text.content, 'book');
			if (book) existing.book.push(book);
			else invalid.book++;
		} else if (text.category === 'spotify') {
			const spotify = parseLiteratureContent(text.content, 'spotify');
			if (spotify) existing.spotify.push(spotify.link);
			else invalid.spotify++;
		}
	}
	return { ...presentation, microsoftSession: true, existing, invalid };
}) satisfies PageServerLoad;

export const actions = {
	default: async ({ request, url, locals }) => {
		const session = locals.sessionData as Session | undefined;
		if (!isMicrosoftSession(session)) {
			return failure(403, 'Log in with Microsoft to import literature.');
		}
		const { literatureText } = await loadLiterature(url);
		if (!literatureText) {
			return failure(404, 'This presentation has no Text labeled "literature".');
		}
		const form = await request.formData();
		const category = form.get('category');
		const source = form.get('entries');
		if (!isLiteratureCategory(category)) return failure(400, 'Choose book or spotify.');
		let parsed: unknown;
		try {
			parsed = JSON5.parse(typeof source === 'string' ? source : '');
		} catch (parseError) {
			return failure(400, `The entries could not be parsed: ${(parseError as Error).message}`);
		}
		if (!Array.isArray(parsed) || parsed.length === 0) {
			return failure(400, 'Paste a non-empty array of entries.');
		}
		const entries: LiteratureMetadata[] = [];
		const problems: string[] = [];
		parsed.forEach((item, index) => {
			const metadata = validateLiteratureMetadata(item, category);
			if (typeof metadata === 'string') problems.push(`Entry ${index + 1}: ${metadata}`);
			else entries.push(metadata);
		});
		if (problems.length) {
			return failure(400, 'Nothing was imported.', { problems });
		}

		const existing = await loadExistingEntries(session.sessionId, literatureText.id);
		const knownLinks = new Set(
			existing
				.filter(({ text }) => text.category === category)
				.map(({ text }) => duplicateKey(parseLiteratureContent(text.content, category)))
		);
		const query = new URLSearchParams({
			'parent-id': literatureText.id,
			inherit: 'true',
			public: 'true',
			'public-action': Action.CONNECT
		});
		let created = 0;
		let skipped = 0;
		const failures: string[] = [];
		// Sequential, so the backend assigns the link order in the pasted order.
		for (const [index, entry] of entries.entries()) {
			if (knownLinks.has(duplicateKey(entry))) {
				skipped++;
				continue;
			}
			const response = await backendAPI.post(
				session.sessionId,
				`/text?${query}`,
				JSON.stringify({ content: JSON.stringify(entry), category, language: 'en' })
			);
			if (response.ok) {
				created++;
				knownLinks.add(duplicateKey(entry));
			} else {
				const name = 'title' in entry ? entry.title : entry.link;
				failures.push(`Entry ${index + 1} (${name}): ${response.status}`);
			}
		}
		const result = { created, skipped };
		return failures.length
			? failure(502, `${failures.length} entries failed.`, { ...result, problems: failures })
			: result;
	}
} satisfies Actions;
