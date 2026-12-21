import type { Hierarchy } from './types';

/**
 * Types of entities.
 */
export enum EntityType {
	PRESENTATION = 'presentation',
	QUESTION = 'question',
	TEXT = 'text',
	NUMBER = 'number',
	FILE = 'file'
}

export const namespaceReadOnlyFields: Record<string, readonly string[]> = {
	'/text': [
		'presentations',
		'text_parents',
		'number_parents',
		'text_children',
		'number_children',
		'link_children',
		'file_parents',
		'file_children'
	],
	'/link': ['text_parents', 'file_parents', 'file_children'],
	'/number': [
		'presentations',
		'text_parents',
		'number_parents',
		'text_children',
		'number_children',
		'file_parents',
		'file_children'
	],
	'/file': [
		'media_type',
		'size',
		'presentations',
		'text_parents',
		'number_parents',
		'link_parents',
		'file_parents',
		'text_children',
		'number_children',
		'link_children',
		'file_children'
	],
	'/group': ['users', 'parent_groups', 'child_groups'],
	'/presentation': ['file_children']
};

export const isKebabCase = (value: string): boolean =>
	value.length > 0 && !/[^a-z0-9-]/.test(value);

export const getRelationshipLabel = (
	hierarchies: Hierarchy[] | undefined,
	parentId: string,
	childId: string
): string | null | undefined =>
	hierarchies?.find(
		(hierarchy) => hierarchy.parent_id === parentId && hierarchy.child_id === childId
	)?.label;

export const getLanguageFlag = (language: string | null | undefined) => {
	switch (language) {
		case 'en':
			return 'icon-[twemoji--flag-united-kingdom]';
		case 'en-US':
			return 'icon-[twemoji--flag-united-states]';
		case 'da':
		case 'da-DK':
			return 'icon-[twemoji--flag-denmark]';
		case 'de':
		case 'de-DE':
			return 'icon-[twemoji--flag-germany]';
		default:
			return undefined;
	}
};
