import { backendAPI } from '$lib/server/apis/backendApi';
import type {
	MessageExtended,
	Presentation,
	PresentationExtended,
	Question,
	Text,
	TextExtended
} from '$lib/types';

import type { PageServerLoad } from './$types';
import { findLiteratureText } from './literature';

export const load: PageServerLoad = async ({ url }) => {
	const presentationPath = url.pathname.split('/presentation/')[1];
	const presentationResponse = await backendAPI.get(
		null,
		'/presentation/path/' + presentationPath + '?hierarchies=true'
	);
	const payload = {
		presentation: {} as Presentation,
		questions: [] as Question[],
		text_children: [] as Text[],
		literatureText: undefined as Text | undefined,
		mapSnapshot: { entities: [] as MessageExtended[], cursor: 0 },
		booksSnapshot: { entities: [] as MessageExtended[], cursor: 0 },
		literatureSnapshot: { entities: [] as TextExtended[], cursor: 0 }
	};

	if (presentationResponse.status === 200) {
		const presentationData = (await presentationResponse.json()) as PresentationExtended;
		payload.presentation = presentationData;
		payload.questions = presentationData.questions ?? [];
		payload.text_children = presentationData.text_children ?? [];
		payload.literatureText = findLiteratureText(presentationData);
		const mapQuestion = payload.questions.find((question) => question.question.includes('map'));
		const booksQuestion = payload.questions.find((question) =>
			question.question.includes('literature')
		);
		// const mapQuestion = payload.questions.find((question) => question.question.includes('map'));
		[payload.mapSnapshot, payload.booksSnapshot, payload.literatureSnapshot] = await Promise.all([
			mapQuestion?.id
				? backendAPI.getSnapshot<MessageExtended>(
						null,
						`/quiz/message/snapshot?parent-id=${encodeURIComponent(mapQuestion?.id)}&include=creation-date&sort=creation-date&direction=desc`
					)
				: Promise.resolve({ entities: [] as MessageExtended[], cursor: 0 }),
			booksQuestion?.id
				? backendAPI.getSnapshot<MessageExtended>(
						null,
						`/quiz/message/snapshot?parent-id=${encodeURIComponent(booksQuestion?.id)}&include=creation-date&sort=creation-date&direction=desc`
					)
				: Promise.resolve({ entities: [] as MessageExtended[], cursor: 0 }),
			payload.literatureText?.id
				? backendAPI.getSnapshot<TextExtended>(
						null,
						`/text/snapshot?parent-id=${encodeURIComponent(payload.literatureText.id)}&include=creation-date&sort=creation-date&direction=desc`
					)
				: Promise.resolve({ entities: [] as TextExtended[], cursor: 0 })
		]);
	} else {
		// TBD: consider rising an error herem,
		// so client side can react accordingly and not show the relevant elements
		// error(404, 'presentationData could not be loaded');
		console.error(404, 'presentationData could not be loaded');
	}
	return { payload };
};
