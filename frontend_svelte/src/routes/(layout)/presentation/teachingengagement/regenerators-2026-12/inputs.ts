import { Action } from '$lib/accessHandler';
import type { SocketIO } from '$lib/socketio.svelte';
import type { MessageExtended } from '$lib/types';

export const presentationStatePrefix = 'regenerators-presentation-state-';

export const inputOptions = [
	{ label: 'Name', question: 'regenerators-names' },
	{ label: 'Map', question: 'regenerators-places' },
	{ label: 'Book', question: 'regenerators-books' },
	{ label: 'Comment', question: 'regenerators-comments' },
	{ label: 'Declaration', question: 'regenerators-declaration' }
] as const;

export type InputQuestion = (typeof inputOptions)[number]['question'];

export function getInputsUrl(url: URL, input?: string | null): string {
	const inputsUrl = new URL(url);
	const presentationPath = inputsUrl.pathname
		.replace(/\/(?:qrcode|inputs)\/?$/, '')
		.replace(/\/$/, '');
	inputsUrl.pathname = `${presentationPath}/inputs`;
	inputsUrl.search = '';
	inputsUrl.hash = '';
	if (input) inputsUrl.searchParams.set('input', input);
	return inputsUrl.toString();
}

export function currentInput(question?: string): InputQuestion | undefined {
	if (!question?.startsWith(presentationStatePrefix)) return;
	const inputQuestion = `regenerators-${question.slice(presentationStatePrefix.length)}`;
	return inputOptions.find((option) => option.question === inputQuestion)?.question;
}

export function inputEnabled(question: string, current?: InputQuestion): boolean {
	const index = inputOptions.findIndex((option) => option.question === question);
	const currentIndex = inputOptions.findIndex((option) => option.question === current);
	return index >= 0 && index <= currentIndex;
}

// The name is stored only in the confidential attribute and is publicly readable.
export function sendName(
	socket: SocketIO<MessageExtended> | undefined,
	parentId: string | undefined,
	name: string
): boolean {
	const pending = socket?.pendingEntities[0];
	if (!socket || !pending || !parentId) return false;
	pending.content = '';
	pending.confidential = name;
	socket.addPendingAccessPolicy(pending.id, { public: true, action: Action.READ });
	socket.submitEntity(pending, parentId, true);
	socket.createPending();
	return true;
}

export function selectedInput(
	requested: string | null,
	current?: InputQuestion
): InputQuestion | undefined {
	if (requested && inputEnabled(requested, current)) return requested as InputQuestion;
	return current;
}
