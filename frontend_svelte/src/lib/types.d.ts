import type { AccountInfo } from '@azure/msal-node';
import type {
	Team as MicrosoftTeam,
	User as MicrosoftProfile
} from '@microsoft/microsoft-graph-types';

import type { Action, IdentityType } from '$lib/accessHandler';
import type { IdentityProvider } from '$lib/identityProvider';
import type { AccountMergeState } from '$lib/server/oauth/accountLink';
import type { SessionStatus } from '$lib/session';
import type { Variant } from '$lib/theming';

// App specific:
export type BackendAPIConfiguration = {
	backendFqdn: string;
	restApiPath: string;
	websocketPath: string;
	socketIOPath: string;
};

// TBD: rename into ServerSession:
export type Session = {
	loggedIn: boolean;
	status?: SessionStatus;
	welcomePending?: boolean;
	sessionOwnerProvider?: IdentityProvider;
	microsoftAccount?: AccountInfo;
	microsoftBackendAccessToken?: { accessToken: string; expiresAt: number };
	linkedinSubject?: string;
	userAgent?: string;
	currentUser?: Me;
	accountMerge?: AccountMergeState;
	sessionId: string;
};

export type ClientSession = {
	loggedIn: boolean;
	sessionId: string;
	sessionOwnerProvider?: IdentityProvider;
	microsoftProfile?: MicrosoftProfile;
	linkedinProfile?: LinkedInProfile;
	currentUser?: Me;
	status?: SessionStatus;
};

export type LinkedInProfile = {
	sub: string;
	name?: string;
	given_name?: string;
	family_name?: string;
	picture?: string;
};

// Sidebar:
// TBD: delete this one after changing +layout.svelte and SidebarContent.svelte in sidebar/iteration to use new types!
// Or just delete the whole history of the sidebar development?
// export type SidebarContent = {
// 	id: string;
// 	name: string;
// 	pathname: string;
// 	icon: string;
// 	items: SidebarItemContent[];
// };

type SidebarLinkContent = {
	id: string;
	name: string;
	pathname?: string;
	hash?: string;
	icon: string;
};

export type SidebarFolderContent = SidebarLinkContent & {
	items: SidebarItemContent[];
};
// export type SidebarFolderContent = {
// 	id: string;
// 	name: string;
// 	pathname?: string;
// 	hash?: string;
// 	icon: string;
// 	items: SidebarItemContent[];
// };
export type SidebarItemContent = SidebarFolderContent | SidebarLinkContent;

// Simplified after refactoring the Sidebar to use only one type:
export type SidebarItem = {
	id: string;
	name: string;
	pathname?: string;
	hash?: string;
	icon: string;
	items?: SidebarItem[];
};

// Access types:
export interface AccessPolicy {
	resource_id: string;
	identity_id?: string; // can be optional for public resources
	action?: Action;
	new_action?: Action; // for updates
	public?: boolean;
	id?: number;
}

// identifies with whom and how a resource can be shared with:
export interface AccessShareOption {
	identity_id?: string;
	identity_name: string;
	identity_type: IdentityType;
	action?: Action; // for existing AccessPolicy for this identity: it's an Action, otherwise undefined
	public?: boolean;
}

export interface Hierarchy {
	child_id: string;
	parent_id: string;
	label?: string | null;
	order?: number; // for ordered hierarchies, i.e. resource hierarchies
	inherit?: boolean; // TBD: Is this one known at all, when receiving the data in frontend?
}

export type Hierarchies = {
	parents?: Hierarchy[];
	children?: Hierarchy[];
};

// Generic for resources - and partially relevant for identities:
// Create a generic type that extends a base type with additional properties
type ExtendEntity<T> = T &
	Partial<
		WithCreationDate &
			WithLastModifiedDate &
			WithAccessRights &
			WithAccessPolicies &
			WithHierarchies
	>;

// Define the additional properties as separate interfaces
interface WithCreationDate {
	creation_date: Date;
}

interface WithLastModifiedDate {
	last_modified_date: Date;
}

// The user's own access rights
// intended for checking this user's rights
// highest permission wins: "own", "write", "read"
interface WithAccessRights {
	access_right: Action; // Adjust the type as needed
}

// Access policies for the resource - that includes other users' access permissions
// intended for sharing operations
interface WithAccessPolicies {
	access_policies: AccessPolicy[];
}

// interface WithAccessShareOptions {
// 	access_share_options: AccessShareOption[];
// }

interface WithHierarchies {
	// TBD: consider adding all relevant hierarchies here,
	// where resource is either child or parent?
	hierarchies: Hierarchy[];
	// hierarchies: {
	// parents: Hierarchy[];
	// children: Hierarchy[];
	// };
	// inherit: boolean;
	// order?: number;
}

// specific resources:
export interface DemoResource {
	id: string;
	name: string;
	description?: string;
	language?: string;
	category?: string;
	category_id?: string;
	tags?: string[];
}

export interface Presentation {
	id: string;
	source: string;
	path?: string;
	questions?: Question[];
	texts?: Text[];
	numbers?: Number[];
}

export interface Text {
	id: string;
	content: string;
	category?: string | null;
	language?: string;
	confidential?: string | null;
	presentations?: Presentation[];
	text_parents?: Text[];
	texts?: Text[];
	number_parents?: Number[];
	numbers?: Number[];
	links?: Link[];
}

export interface Link {
	id: string;
	url: string;
	text_parents?: Text[];
}

export interface Number {
	id: string;
	value: number;
	category?: string | null;
	presentations?: Presentation[];
	text_parents?: Text[];
	texts?: Text[];
	number_parents?: Number[];
	numbers?: Number[];
}

export interface Question {
	id: string;
	question: string;
	language: string;
	presentations?: string[]; // TBD: model presentation properly
	messages?: MessageExtended[]; // TBD: consider if | Message[] is needed?
	numericals?: NumericalExtended[]; // TBD: consider if | Numerical[] is needed?
}
export interface Message {
	id: string;
	content: string;
	language: string;
	// Plaintext at the API boundary; stored encrypted at rest by the backend. Not used yet.
	confidential?: string | null;
}

export interface Numerical {
	id: string;
	value: number;
	tolerance?: number;
}

// add all specific resources that share the extension properties here:
export type DemoResourceExtended = ExtendEntity<DemoResource>;
export type PresentationExtended = ExtendEntity<Presentation>;
export type TextExtended = ExtendEntity<Text>;
export type LinkExtended = ExtendEntity<Link>;
export type NumberExtended = ExtendEntity<Number>;
export type QuestionExtended = ExtendEntity<Question>;
export type MessageExtended = ExtendEntity<Message>;
export type NumericalExtended = ExtendEntity<Numerical>;

// TBD: consider moving this, to where it is used locally
// in protected/backend-demo-resource: +page.svelte;
// needs to be defined client side!
export interface DemoResourceWithCreationDate extends DemoResource {
	creation_date: Date;
}

// Identity specific:

// `id` is always a reliable, unique string selector. The public identity is a
// client-side singleton that uses the PUBLIC_IDENTITY_ID sentinel (see accessHandler.ts).
export type Identity = {
	id: string;
	name: string;
	type: IdentityType;
};

export type User = {
	id: string;
	azure_user_id: string | null;
	azure_tenant_id: string | null;
	linkedin_user_id: string | null;
	is_active: boolean;
	azure_groups: AzureGroup[];
	ueber_groups?: UeberGroup[]; // TBD: fix
	groups?: Group[]; // TBD: fix
	sub_groups?: SubGroup[]; // TBD: fix
	sub_sub_groups?: SubSubGroup[]; // TBD: fix
};

type UserProfile = {
	id: string;
	theme_color?: string;
	theme_variant?: Variant; // from theming.ts
	contrast?: number;
	user_id: string; // TBD: remove
};

type UserAccount = {
	id: string;
	user_id: string;
	is_publicAIIuser: boolean;
};

// matches Me in models/identities/backend API
export type Me = User & {
	azure_token_roles?: string[];
	azure_token_groups?: string[];
	user_profile: UserProfile;
	user_account: UserAccount;
};

type AzureGroup = {
	id: string;
	azure_tenant_id: string;
	azure_users: User[];
};

export type UeberGroup = {
	id: string;
	name: string;
	description?: string;
	users?: User[];
	groups?: Group[];
};

export type Group = {
	id: string;
	name: string;
	description?: string;
	category?: string | null;
	users?: User[];
	parent_groups?: Group[];
	child_groups?: Group[];
};

export type SubGroup = {
	id: string;
	name: string;
	description?: string;
	users?: User[];
	sub_sub_groups?: SubSubGroup[];
};

export type SubSubGroup = {
	id: string;
	name: string;
	description?: string;
	users?: User[];
};

export type UserExtended = ExtendEntity<User>;
export type UeberGroupExtended = ExtendEntity<UeberGroup>;
export type GroupExtended = ExtendEntity<Group>;
export type SubGroupExtended = ExtendEntity<SubGroup>;
export type SubSubGroupExtended = ExtendEntity<SubSubGroup>;
export type MicrosoftTeamExtended = MicrosoftTeam & Partial<WithAccessRights & WithAccessPolicies>;

export type AnyEntityExtended =
	| DemoResourceExtended
	| PresentationExtended
	| TextExtended
	| LinkExtended
	| NumberExtended
	| NumericalExtended
	| UserExtended
	| MessageExtended
	| QuestionExtended
	| UeberGroupExtended
	| GroupExtended
	| SubGroupExtended
	| SubSubGroupExtended;

export type AnyIdentity = UeberGroup | Group | SubGroup | SubSubGroup;
export type AnyIdentityExtended =
	UeberGroupExtended | GroupExtended | SubGroupExtended | SubSubGroupExtended;
