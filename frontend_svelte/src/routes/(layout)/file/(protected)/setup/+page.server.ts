import { error } from '@sveltejs/kit';

import { IdentityType, PUBLIC_IDENTITY_ID } from '$lib/accessHandler';
import { backendAPI } from '$lib/server/apis/backendApi';
import { microsoftGraph } from '$lib/server/apis/msgraph';
import type { AccessPolicy, FileExtended, Identity } from '$lib/types';

import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ locals }) => {
	const { sessionId, currentUser } = locals.sessionData;
	const [snapshot, policyResponse, teams, allIdentities] = await Promise.all([
		backendAPI.getSnapshot<FileExtended>(
			sessionId,
			'/file/snapshot?include=creation-date&include=last-modified-date&include=access-right&include=hierarchies&sort=creation-date&direction=desc'
		),
		backendAPI.get(sessionId, '/access/policy/resource/type/File'),
		microsoftGraph.getAttachedTeamsAsIdentities(sessionId, currentUser?.azure_token_groups),
		backendAPI.getAllIdentities(sessionId)
	]);
	if (!policyResponse.ok) error(policyResponse.status, 'File access policies could not be loaded');
	const policies: AccessPolicy[] = await policyResponse.json();
	const policiesByFile = Object.groupBy(policies, (policy) => policy.resource_id);
	for (const file of snapshot.entities) file.access_policies = policiesByFile[file.id] ?? [];

	const identities: Identity[] = [
		...teams,
		...allIdentities,
		{ id: PUBLIC_IDENTITY_ID, name: 'All users', type: IdentityType.PUBLIC }
	];
	return { payload: { snapshot, identities } };
};
