import { error } from '@sveltejs/kit';

import { type Action, IdentityType, PUBLIC_IDENTITY_ID } from '$lib/accessHandler';
import { backendAPI } from '$lib/server/apis/backendApi';
import { microsoftGraph } from '$lib/server/apis/msgraph';
import type { FileExtended, Identity } from '$lib/types';

import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals, params }) => {
	const { sessionId, currentUser } = locals.sessionData;
	const { entity: file, cursor } = await backendAPI.getEntity<FileExtended>(
		sessionId,
		'/file/' + encodeURIComponent(params.id)
	);
	const [policies, teams, allIdentities, accessResponse] = await Promise.all([
		backendAPI.getAccessPolicies(sessionId, [file.id]),
		microsoftGraph.getAttachedTeamsAsIdentities(sessionId, currentUser?.azure_token_groups),
		backendAPI.getAllIdentities(sessionId),
		backendAPI.get(sessionId, '/access/right/resource/' + file.id)
	]);
	if (!accessResponse.ok) error(accessResponse.status, 'File access could not be loaded');
	const accessRight: Action | null = await accessResponse.json();
	if (accessRight !== null) file.access_right = accessRight;
	file.access_policies = policies;
	const identities: Identity[] = [
		...teams,
		...allIdentities,
		{ id: PUBLIC_IDENTITY_ID, name: 'All users', type: IdentityType.PUBLIC }
	];
	return { payload: { snapshot: { entities: [file], cursor }, identities } };
};
