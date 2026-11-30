export const presentationStatePrefix = 'regenerators-presentation-state-';

export const inputOptions = [
	{ label: 'Name', question: 'regenerators-names' },
	{ label: 'Map', question: 'regenerators-places' },
	{ label: 'Book', question: 'regenerators-books' },
	{ label: 'Comment', question: 'regenerators-comments' }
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

export function selectedInput(
	requested: string | null,
	current?: InputQuestion
): InputQuestion | undefined {
	if (requested && inputEnabled(requested, current)) return requested as InputQuestion;
	return current;
}
