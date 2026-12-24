import type { ConnectableType } from '$components/ConnectDialog.svelte';
import type { AnyEntityExtended, Hierarchy } from '$lib/types';

export const connectDialogResourceId = 'text-intro';

export const connectDialogEntities: Partial<Record<ConnectableType, AnyEntityExtended[]>> = {
	presentation: [
		{ id: 'presentation-kickoff', source: 'Kick-off presentation', path: '/kick-off' },
		{ id: 'presentation-review', source: 'Quarterly review', path: '/quarterly-review' },
		{ id: 'presentation-workshop', source: 'Design workshop', path: '/design-workshop' }
	],
	text: [
		{ id: 'text-intro', content: 'Introduction' },
		{ id: 'text-agenda', content: 'Agenda', category: 'planning' },
		{ id: 'text-summary', content: 'Summary' },
		{ id: 'text-notes', content: 'Speaker notes' }
	],
	number: [
		{ id: 'number-budget', value: 12000, category: 'finance' },
		{ id: 'number-attendees', value: 42 }
	],
	file: [
		{
			id: 'file-logo',
			name: 'Logo.svg',
			media_type: 'image/svg+xml',
			size: 2048,
			category: null,
			language: null
		},
		{
			id: 'file-handout',
			name: 'Handout.pdf',
			media_type: 'application/pdf',
			size: 40960,
			category: 'hand-out',
			language: null
		},
		{
			id: 'file-recording',
			name: 'Recording.mp4',
			media_type: 'video/mp4',
			size: 1048576,
			category: null,
			language: null
		}
	],
	link: [
		{ id: 'link-docs', url: 'https://example.com/docs' },
		{ id: 'link-repo', url: 'https://example.com/repo' }
	]
};

export const connectDialogHierarchies: Hierarchy[] = [
	{ parent_id: 'presentation-kickoff', child_id: 'number-attendees', order: 1 },
	{
		parent_id: 'presentation-kickoff',
		child_id: 'text-intro',
		order: 2,
		inherit: true,
		label: 'Opening'
	},
	{ parent_id: 'presentation-kickoff', child_id: 'text-summary', order: 3 },
	{ parent_id: 'text-agenda', child_id: 'file-logo', order: 1 },
	{ parent_id: 'text-agenda', child_id: 'text-intro', order: 2 },
	{ parent_id: 'text-intro', child_id: 'file-handout', order: 1, inherit: true },
	{ parent_id: 'text-intro', child_id: 'link-docs', order: 2 },
	{ parent_id: 'text-intro', child_id: 'number-budget', order: 3, label: 'Cost' }
];
