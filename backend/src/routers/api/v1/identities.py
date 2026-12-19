import logging
from typing import Annotated, Optional, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from core.security import (
    Guards,
    LinkedInGuard,
    MicrosoftGuard,
    check_token_against_guards,
    check_token_against_guards_with_status,
    get_http_access_token_payload,
)
from core.types import (
    CollectionInclude,
    CollectionSort,
    GuardTypes,
    IdentityProvider,
    SortDirection,
)
from crud.account_merge import AccountMergeCRUD
from crud.identity import (
    GroupCRUD,
    SubGroupCRUD,
    SubSubGroupCRUD,
    UeberGroupCRUD,
    UserCRUD,
)
from models.identity import (
    AccountLinkResult,
    AccountMergeConfirm,
    AccountMergePreview,
    Group,
    GroupCreate,
    GroupExtended,
    GroupRead,
    GroupUpdate,
    Me,
    MeUpdate,
    SubGroup,
    SubGroupCreate,
    SubGroupExtended,
    SubGroupRead,
    SubGroupUpdate,
    SubSubGroupCreate,
    SubSubGroupExtended,
    UeberGroup,
    UeberGroupCreate,
    UeberGroupExtended,
    UeberGroupRead,
    UeberGroupUpdate,
    User,
    UserCreate,
    UserRead,
    UserUpdate,
)

from .account_linking import (
    account_identity,
    cleanup_unlinked_provider,
    complete_merge_cleanup,
    invalidate_merged_user_sessions,
    link_identities,
)
from .base import BaseView

logger = logging.getLogger(__name__)

user_router = APIRouter()
account_link_router = APIRouter()
user_view = BaseView(UserCRUD)


# note: self-sign-up through security - controlled by token content,
# that means, controlled by group and user membership from Azure Identity Provider!
# The roles assigned to users and groups decide about sign-up here.
# This function allows admins to sign up users through API on top of that.

# region User:


@user_router.post("/", status_code=201)
async def post_user(
    user: UserCreate,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))
    ),
) -> User:
    """Creates a new user."""
    logger.info("POST user")
    return await user_view.post(
        user,
        token_payload,
        guards,
    )


@user_router.post("/azure/invite/{azure_user_id}", status_code=201)
async def post_invite_azure_user(
    azure_user_id: str,  # The Azure user ID to invite as path parameter
    azure_tenant_id: Annotated[
        Optional[UUID], Query(alias="azure-tenant-id")
    ] = None,  # The Azure tenant ID as optional query parameter
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))
    ),
) -> User:
    """Invites an existing user in Azure as new user in the app."""
    logger.info("POST user invite")
    current_user = await check_token_against_guards(token_payload, guards)
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    async with UserCRUD() as crud:
        invited_user = await crud.create_invited_azure_user(
            current_user, UUID(azure_user_id), azure_tenant_id
        )
    return User.model_validate(invited_user)


@user_router.get("/me", status_code=200)
async def get_me(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]), LinkedInGuard())),
) -> Me:
    """Returns the current user with account and profile or creates through self-sign-up."""
    current_user, status_code = await check_token_against_guards_with_status(
        token_payload, guards
    )
    if status_code is not None:
        response.status_code = status_code
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    async with UserCRUD() as crud:
        me = await crud.read_me(current_user)
    me = Me.model_validate(me)
    return me


@account_link_router.post("/me/link/preview", status_code=200)
async def post_account_link_preview(
    x_account_link_authorization: Annotated[str, Header()],
    token_payload=Depends(get_http_access_token_payload),
) -> AccountLinkResult | AccountMergePreview:
    """Attach an unclaimed provider identity or return a confirmed-merge preview."""
    survivor_identity, source_identity = await link_identities(
        token_payload, x_account_link_authorization
    )
    async with AccountMergeCRUD() as crud:
        result = await crud.link_or_preview(
            survivor_identity.provider,
            survivor_identity.claims,
            source_identity.provider,
            source_identity.claims,
        )
    if isinstance(result, AccountMergePreview):
        return result
    return AccountLinkResult(result=result)


@account_link_router.post("/me/link/confirm", status_code=204)
async def post_account_merge_confirm(
    confirmation: AccountMergeConfirm,
    x_account_link_authorization: Annotated[str, Header()],
    token_payload=Depends(get_http_access_token_payload),
) -> None:
    """Revalidate both provider proofs and atomically merge their internal users."""
    survivor_identity, source_identity = await link_identities(
        token_payload, x_account_link_authorization
    )
    if await complete_merge_cleanup(confirmation.preview_hash):
        return
    async with AccountMergeCRUD() as crud:
        survivor_id, source_id = await crud.merge_provider_users(
            survivor_identity.provider,
            survivor_identity.claims,
            source_identity.provider,
            source_identity.claims,
            confirmation.preview_hash,
            confirmation.choices,
        )
    await invalidate_merged_user_sessions(
        {survivor_id, source_id}, confirmation.preview_hash
    )


@account_link_router.delete("/me/link/{provider}", status_code=204)
async def delete_account_link(
    provider: IdentityProvider,
    token_payload=Depends(get_http_access_token_payload),
) -> None:
    """Remove an inactive linked provider while retaining the current provider."""
    retained_identity = await account_identity(token_payload, provider)
    async with AccountMergeCRUD() as crud:
        try:
            user, identifier = await crud.prepare_provider_unlink(
                retained_identity.provider, retained_identity.claims, provider
            )
            if user.id is None:
                raise HTTPException(status_code=409, detail="User is incomplete.")
            await cleanup_unlinked_provider(user.id, provider, identifier)
            await crud.session.commit()
        except BaseException:
            await crud.session.rollback()
            raise


@user_router.get("/", status_code=200)
async def get_all_users(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["Admin"]))),
) -> list[UserRead]:
    """Returns all users."""
    return await user_view.get(token_payload, guards, response=response)


@user_router.get("/azure/{azure_user_id}", status_code=200)
async def get_user_by_azure_user_id(
    response: Response,
    azure_user_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> UserRead:
    """Returns a user based on its azure user id."""
    logger.info("GET user by azure_user_id")
    current_user = await check_token_against_guards(token_payload, guards)
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    async with user_view.crud() as crud, user_view.entity_response(crud, response):
        user = await crud.read_by_azure_user_id(azure_user_id, current_user)
    return user


@user_router.get("/{user_id}", status_code=200)
async def get_user_by_id(
    response: Response,
    user_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> UserRead:
    """Returns a user with a specific user_id."""
    return await user_view.get_by_id(user_id, token_payload, guards, response=response)


@user_router.put("/me", status_code=200)
async def put_me(
    user: MeUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]), LinkedInGuard())),
) -> Me:
    """Updates the current user with account and profile."""
    current_user = await check_token_against_guards(token_payload, guards)
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if current_user.user_id != user.id:
        raise HTTPException(status_code=403, detail="Forbidden.")
    async with UserCRUD() as crud:
        me = await crud.update_me(current_user, user)
    me.azure_token_roles = current_user.azure_token_roles
    me.azure_token_groups = current_user.azure_token_groups
    me = Me.model_validate(me)
    return me


@user_router.put("/{user_id}", status_code=200)
async def put_user(
    user_id: UUID,
    user: UserUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> User:
    """Updates a user."""
    return await user_view.put(
        user_id,
        user,
        token_payload,
        guards,
    )


@user_router.delete("/{user_id}", status_code=200)
async def delete_user(
    user_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> None:  # User:
    """Deletes a user."""
    return await user_view.delete(user_id, token_payload, guards)


# endregion User

# region UeberGroup:

ueber_group_router = APIRouter()
ueber_group_view = BaseView(UeberGroupCRUD)


@ueber_group_router.post("/", status_code=201)
async def post_ueber_group(
    ueber_group: UeberGroupCreate,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))
    ),
) -> UeberGroup:  # type: ignore[valid-type]
    """Creates a new ueber_group."""
    logger.info("POST ueber_group")
    return await ueber_group_view.post(
        ueber_group,
        token_payload,
        guards,
    )


@ueber_group_router.post("/{ueber_group_id}/group", status_code=201)
async def post_group_to_uebergroup(
    group: GroupCreate,
    ueber_group_id: UUID,
    inherit: Annotated[bool, Query()] = True,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))
    ),
) -> SubGroup:  # type: ignore[valid-type]
    """Creates a new group as a child of an ueber_group with ueber_group_id."""
    logger.info("POST group to ueber_group")
    return await group_view.post(
        group, token_payload, guards, ueber_group_id, inherit=inherit
    )


@ueber_group_router.get("/", status_code=200)
async def get_all_ueber_groups(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[UeberGroupRead]:
    """Returns all ueber_groups."""
    return await ueber_group_view.get(token_payload, guards, response=response)


@ueber_group_router.get("/snapshot", status_code=200)
async def get_ueber_group_entity_snapshot(
    response: Response,
    include: Annotated[list[CollectionInclude] | None, Query()] = None,
    sort: Annotated[CollectionSort | None, Query()] = None,
    direction: Annotated[SortDirection, Query()] = SortDirection.ascending,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[UeberGroupExtended]:  # type: ignore[valid-type]
    """Returns an optionally enriched ueber-group snapshot."""
    snapshot = await ueber_group_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, response=response
    )
    return cast(list[UeberGroupExtended], snapshot.items)


@ueber_group_router.get("/{ueber_group_id}", status_code=200)
async def get_ueber_group_by_id(
    response: Response,
    ueber_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> UeberGroupRead:
    """Returns an ueber_group with a specific ueber_group_id."""
    return await ueber_group_view.get_by_id(
        ueber_group_id, token_payload, guards, response=response
    )


@ueber_group_router.put("/{ueber_group_id}", status_code=200)
async def put_ueber_group(
    ueber_group_id: UUID,
    ueber_group: UeberGroupUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> UeberGroup:  # type: ignore[valid-type]
    """Updates an ueber_group."""
    return await ueber_group_view.put(
        ueber_group_id,
        ueber_group,
        token_payload,
        guards,
    )


@ueber_group_router.delete("/{ueber_group_id}", status_code=200)
async def delete_ueber_group(
    ueber_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))),
) -> None:
    """Deletes an ueber_group."""
    return await ueber_group_view.delete(ueber_group_id, token_payload, guards)


# endregion UeberGroup

# region Group:


group_router = APIRouter()
group_view = BaseView(GroupCRUD)


@group_router.post("/", status_code=201)
async def post_group(
    group: GroupCreate,
    parent_id: Annotated[UUID | None, Query(alias="parent-id")] = None,
    inherit: bool = False,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))
    ),
) -> Group:  # type: ignore[valid-type]
    """Creates a standalone group or a child of another group."""
    logger.info("POST group")
    return await group_view.post(
        group,
        token_payload,
        guards,
        parent_id=parent_id,
        inherit=inherit,
    )


@group_router.post("/{group_id}/subgroup", status_code=201)
async def post_sub_group_to_group(
    sub_group: SubGroupCreate,
    group_id: UUID,
    inherit: Annotated[bool, Query()] = True,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["Admin"]))
    ),
) -> SubGroup:  # type: ignore[valid-type]
    """Creates a new sub_group as a child of group with group_id."""
    logger.info("POST sub_group to group")
    return await sub_group_view.post(
        sub_group, token_payload, guards, group_id, inherit=inherit
    )


@group_router.get("/", status_code=200)
async def get_all_groups(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[GroupRead]:
    """Returns all groups."""
    return await group_view.get(token_payload, guards, response=response)


@group_router.get("/snapshot", status_code=200)
async def get_group_entity_snapshot(
    response: Response,
    parent_id: Annotated[UUID | None, Query(alias="parent-id")] = None,
    include: Annotated[list[CollectionInclude] | None, Query()] = None,
    sort: Annotated[CollectionSort | None, Query()] = None,
    direction: Annotated[SortDirection, Query()] = SortDirection.ascending,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[GroupExtended]:  # type: ignore[valid-type]
    """Returns an optionally enriched group snapshot."""
    snapshot = await group_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, parent_id, response=response
    )
    return cast(list[GroupExtended], snapshot.items)


@group_router.get("/{group_id}", status_code=200)
async def get_group_by_id(
    response: Response,
    group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> GroupRead:
    """Returns a group with a specific group_id."""
    return await group_view.get_by_id(
        group_id, token_payload, guards, response=response
    )


@group_router.put("/{group_id}", status_code=200)
async def put_group(
    group_id: UUID,
    group: GroupUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> Group:  # type: ignore[valid-type]
    """Updates a group."""
    return await group_view.put(
        group_id,
        group,
        token_payload,
        guards,
    )


@group_router.delete("/{group_id}", status_code=200)
async def delete_group(
    group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> None:
    """Deletes a group."""
    return await group_view.delete(group_id, token_payload, guards)


# endregion Group

# region SubGroup:

sub_group_router = APIRouter()
sub_group_view = BaseView(SubGroupCRUD)


# Since stand-alone sub_groups are no longer allowed, this route is not needed anymore.
# Get back in again,if the CRUD for sub_groups initializes
# the super.__init__ with the allow_standalone=True!
# @sub_group_router.post("/", status_code=201)
# async def post_sub_group(
#     sub_group: SubGroupCreate,
#     token_payload=Depends(get_http_access_token_payload),
# ) -> SubGroup:
#     """Creates a new sub_group."""
#     logger.info("POST sub_group")
#     return await sub_group_view.post(
#         sub_group,
#         token_payload,
#         guards,
#     )


@sub_group_router.post("/{sub_group_id}/subsubgroup", status_code=201)
async def post_sub_sub_group_to_sub_group(
    sub_sub_group: SubSubGroupCreate,
    sub_group_id: UUID,
    inherit: Annotated[bool, Query()] = True,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))
    ),
) -> SubGroup:  # type: ignore[valid-type]
    """Creates a new sub_sub_group as a child of sub_group with sub_group_id."""
    logger.info("POST sub_sub_group to sub_group")
    return await sub_sub_group_view.post(
        sub_sub_group, token_payload, guards, sub_group_id, inherit=inherit
    )


@sub_group_router.get("/", status_code=200)
async def get_all_sub_groups(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[SubGroupRead]:
    """Returns all sub_groups."""
    return await sub_group_view.get(token_payload, guards, response=response)


@sub_group_router.get("/snapshot", status_code=200)
async def get_sub_group_entity_snapshot(
    response: Response,
    include: Annotated[list[CollectionInclude] | None, Query()] = None,
    sort: Annotated[CollectionSort | None, Query()] = None,
    direction: Annotated[SortDirection, Query()] = SortDirection.ascending,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> list[SubGroupExtended]:  # type: ignore[valid-type]
    """Returns an optionally enriched sub-group snapshot."""
    snapshot = await sub_group_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, response=response
    )
    return cast(list[SubGroupExtended], snapshot.items)


@sub_group_router.get("/{sub_group_id}", status_code=200)
async def get_sub_group_by_id(
    response: Response,
    sub_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> SubGroupRead:
    """Returns a sub_group with a specific sub_group_id."""
    return await sub_group_view.get_by_id(
        sub_group_id, token_payload, guards, response=response
    )


@sub_group_router.put("/{sub_group_id}", status_code=200)
async def put_sub_group(
    sub_group_id: UUID,
    sub_group: SubGroupUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> SubGroup:  # type: ignore[valid-type]
    """Updates a sub_group."""
    return await sub_group_view.put(
        sub_group_id,
        sub_group,
        token_payload,
        guards,
    )


@sub_group_router.delete("/{sub_group_id}", status_code=200)
async def delete_sub_group(
    sub_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> None:
    """Deletes a sub_group."""
    return await sub_group_view.delete(sub_group_id, token_payload, guards)


# endregion SubGroup

# region SubSubGroup:

sub_sub_group_router = APIRouter()
sub_sub_group_view = BaseView(SubSubGroupCRUD)


# Since stand-alone sub_sub_groups are no longer allowed, this route is not needed anymore.
# Get back in again,if the CRUD for sub_sub_groups initializes
# the super.__init__ with the allow_standalone=True!
# @sub_sub_group_router.post("/", status_code=201)
# async def post_sub_sub_group(
#     sub_sub_group: SubGroupCreate,
#     token_payload=Depends(get_http_access_token_payload),
# ) -> SubGroup:
#     """Creates a new sub_sub_group."""
#     logger.info("POST sub_sub_group")
#     return await sub_sub_group_view.post(
#         sub_sub_group,
#         token_payload,
#         guards,
#     )


@sub_sub_group_router.get("/", status_code=200)
async def get_all_sub_sub_groups(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["Admin"]))),
) -> list[SubGroupRead]:
    """Returns all sub_sub_groups."""
    return await sub_sub_group_view.get(token_payload, guards, response=response)


@sub_sub_group_router.get("/snapshot", status_code=200)
async def get_sub_sub_group_entity_snapshot(
    response: Response,
    include: Annotated[list[CollectionInclude] | None, Query()] = None,
    sort: Annotated[CollectionSort | None, Query()] = None,
    direction: Annotated[SortDirection, Query()] = SortDirection.ascending,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(Guards(MicrosoftGuard(roles=["Admin"]))),
) -> list[SubSubGroupExtended]:  # type: ignore[valid-type]
    """Returns an optionally enriched sub-sub-group snapshot."""
    snapshot = await sub_sub_group_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, response=response
    )
    return cast(list[SubSubGroupExtended], snapshot.items)


@sub_sub_group_router.get("/{sub_sub_group_id}", status_code=200)
async def get_sub_sub_group_by_id(
    response: Response,
    sub_sub_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(roles=["User"]))),
) -> SubGroupRead:
    """Returns a sub_sub_group with a specific sub_sub_group_id."""
    return await sub_sub_group_view.get_by_id(
        sub_sub_group_id, token_payload, guards, response=response
    )


@sub_sub_group_router.put("/{sub_sub_group_id}", status_code=200)
async def put_sub_sub_group(
    sub_sub_group_id: UUID,
    sub_sub_group: SubGroupUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> SubGroup:  # type: ignore[valid-type]
    """Updates a sub_sub_group."""
    return await sub_sub_group_view.put(
        sub_sub_group_id,
        sub_sub_group,
        token_payload,
        guards,
    )


@sub_sub_group_router.delete("/{sub_sub_group_id}", status_code=200)
async def delete_sub_sub_group(
    sub_sub_group_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards=Depends(Guards(MicrosoftGuard(scopes=["api.write"], roles=["User"]))),
) -> None:
    """Deletes a sub_sub_group."""
    return await sub_sub_group_view.delete(sub_sub_group_id, token_payload, guards)


# endregion SubSubGroup
