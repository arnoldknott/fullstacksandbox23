import { backendAPI } from '$lib/server/apis/backendApi';
import type { QuestionExtended } from '$lib/types';

import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals }) => {
	const sessionId = locals.sessionData.sessionId;
	const snapshot = await backendAPI.getSnapshot<QuestionExtended>(
		sessionId,
		'/quiz/question/snapshot'
	);
	return { questionsData: snapshot.entities, questionCursor: snapshot.cursor };
};
