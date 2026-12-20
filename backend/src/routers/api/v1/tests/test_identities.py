import uuid
from datetime import datetime, timedelta
from typing import Awaitable, Callable, List

import pytest
from fastapi import FastAPI, Response
from httpx2 import AsyncClient
from sqlmodel import select

from core.authentication.base import VerifiedIdentity
from core.config import config
from core.databases import get_async_session
from core.security import provide_http_token_payload
from core.types import Action, CurrentUserData, IdentityProvider, IdentityType
from crud.access import AccessLoggingCRUD
from crud.identity import UserCRUD
from models.identity import (
    Group,
    GroupRead,
    Me,
    ThemeVariants,
    User,
    UserAccount,
    UserProfile,
    UserRead,
)
from models.protected_resource import ProtectedResourceRead
from routers.api.v1.access import post_relationship
from routers.api.v1.identities import (
    delete_group,
    get_user_by_id,
    post_invite_azure_user,
)
from tests.utils import (
    current_user_data_admin,
    many_test_azure_users,
    many_test_groups,
    many_test_sub_groups,
    many_test_sub_sub_groups,
    many_test_ueber_groups,
    token_admin_read,
    token_admin_read_write,
    token_payload_one_group,
    token_payload_roles_admin,
    token_payload_roles_user,
    token_payload_scope_api_read,
    token_payload_scope_api_read_write,
    token_payload_scope_api_write,
    token_payload_tenant_id,
    token_payload_user_id,
    token_user1_read,
    token_user1_read_groups,
    token_user1_read_write,
    token_user1_read_write_groups,
    token_user2_read,
    token_user2_read_write,
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_recursive_group_relationship_names(
    async_client, app_override_provide_http_token_payload
):
    parent = await async_client.post("/api/v1/group/", json={"name": "Parent"})
    assert parent.status_code == 201, parent.text
    parent_id = parent.json()["id"]
    child = await async_client.post(
        f"/api/v1/group/?parent-id={parent_id}", json={"name": "Child"}
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["id"]

    parent_read = await async_client.get(f"/api/v1/group/{parent_id}")
    assert parent_read.status_code == 200, parent_read.text
    assert [group["id"] for group in parent_read.json()["child_groups"]] == [child_id]
    assert "groups" not in parent_read.json()
    assert "ueber_groups" not in parent_read.json()
    assert "sub_groups" not in parent_read.json()

    child_read = await async_client.get(f"/api/v1/group/{child_id}")
    assert child_read.status_code == 200, child_read.text
    assert [group["id"] for group in child_read.json()["parent_groups"]] == [parent_id]
    assert "group_parents" not in child_read.json()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_recursive_groups_and_categories(
    async_client, app_override_provide_http_token_payload
):
    root = await async_client.post(
        "/api/v1/group/", json={"name": "Root", "category": "ueber-group"}
    )
    assert root.status_code == 201, root.text
    root_id = root.json()["id"]
    child = await async_client.post(
        f"/api/v1/group/?parent-id={root_id}&inherit=true",
        json={"name": "Child", "category": "group"},
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["id"]
    grandchild = await async_client.post(
        f"/api/v1/group/?parent-id={child_id}&inherit=true",
        json={"name": "Grandchild", "category": "group"},
    )
    assert grandchild.status_code == 201, grandchild.text
    other_parent = await async_client.post("/api/v1/group/", json={"name": "Other"})
    assert other_parent.status_code == 201, other_parent.text
    assert other_parent.json()["category"] is None
    invalid_create = await async_client.post(
        "/api/v1/group/", json={"name": "Invalid", "category": ""}
    )
    assert invalid_create.status_code == 422, invalid_create.text
    linked = await async_client.post(
        f"/api/v1/access/hierarchy/{other_parent.json()['id']}/child/{child_id}"
    )
    assert linked.status_code == 201, linked.text

    read = await async_client.get(f"/api/v1/group/{root_id}")
    assert read.status_code == 200, read.text
    assert [group["id"] for group in read.json()["child_groups"]] == [child_id]
    assert not read.json()["child_groups"][0].get("child_groups")
    snapshot = await async_client.get(f"/api/v1/group/snapshot?parent-id={root_id}")
    assert snapshot.status_code == 200, snapshot.text
    assert {group["id"] for group in snapshot.json()} == {
        child_id,
        grandchild.json()["id"],
    }

    invalid = await async_client.put(
        f"/api/v1/group/{child_id}", json={"category": "Invalid Category"}
    )
    assert invalid.status_code == 422, invalid.text
    updated = await async_client.put(
        f"/api/v1/group/{child_id}", json={"category": "sub-group"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["category"] == "sub-group"
    cleared = await async_client.put(
        f"/api/v1/group/{child_id}", json={"category": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["category"] is None
    cycle = await async_client.post(
        f"/api/v1/access/hierarchy/{child_id}/child/{root_id}"
    )
    assert cycle.status_code == 409, cycle.text


# Passing tests:
# ✔︎ admin user creates a user
# ✔︎ admin user reads all users
# ✔︎ admin user reads a user by azure id
# ✔︎ admin user reads a user by id
# ✔︎ regular user reads itself by azure_id
# ✔︎ regular user reads itself by id
# ✔︎ regular user updates itself
# ✔︎ admin user updates a user -> is_active is the only thing, that can get updated
# ✔︎ admin user deletes a user
# ✔︎ regular user deletes itself
# ✔︎ last_accessed_at is updated on every create, read and update (unless admin access another user)
# groups: groups are not part of the user endpoints - need their own endpoints, but security is taking care of the sign-up!
# ✔︎ users connections to groups are created in the database - checked through security tests: adding a new group to a user.
# ✔︎ a user, that is already signed up was added in Azure to a new group: does the new connection show up in the database?
# ✔︎ user invites other azure user
# ✔︎ user invites other azure user from another tenant
# ✔︎ invited user self-signs-up and creates user_account and user_profile
# X user reactivates itself - keeps old user_account and user_profile

# Failing tests:
# - modify the user_id
# No token / invalid token provided
# ✔︎ read all user
# ✔︎ read user by azure_id
# ✔︎ read user by id
# ✔︎ update user
# ✔︎ delete user
# Regular user (not admin):
# ✔︎ wants to create another user
# ✔︎ wants to read all user
# ✔︎ wants to update another user
# ✔︎ wants to read another user by id
# ✔︎ wants to read another user by azure id
# ✔︎ regular user wants to delete another user

# Identity tests:
# ✔︎ all endpoints of ueber-group
# ✔︎ all endpoints of group
# ✔︎ all endpoints of sub-group
# ✔︎ all endpoints of sub-sub-group

# Hierarchy tests:
# ✔ add user to ueber-group and remove again
# ✔︎ bulk add users to ueber-group and bulk remove again
# ✔︎ bulk add groups to ueber-group and bulk remove again
# ✔︎ add user to group and remove again
# ✔︎ bulk add users to group and bulk remove again
# ✔︎ bulk add sub-groups to group and bulk remove again
# ✔︎ add user to sub-group and remove again
# ✔︎ bulk add users to sub-group and bulk remove again
# ✔︎ bulk add sub-sub-groups to sub-group and bulk remove again
# ✔ add user to sub-sub-group and remove again
# ✔︎ bulk add users to sub-sub-group and bulk remove again
# ✔︎ add user to group without inheriting group
# ✔︎ add group to ueber-group and delete again
# ✔︎ add sub-group to group and delete again
# ✔︎ add sub-sub-group to sub-group and delete again
# ✔︎ add sub_group and sub_sub_group to ueber_group fails
# ✔ add sub_sub_group to group fails
# ✔ access to resource through inheritance (user from any group) and logging access
# ✔ access to resource through inheritance (user from any group) without inheritance
# ✔ access to resource through inheritance through multiple generations (user in ueber-group can access resource in sub-sub-group)
# ✔ access to resource through inheritance through multiple generations with lack of inheritance
# ✔ user inherits access to resource from group, group gets deleted, user no longer has access to resource
# ✔ admin deletes a parent with children, that cannot be standalone results in also deleting the children
# ✔ admin deletes a parent with children, that can be standalone does not delete the child
# ✔ admin deletes a parent with children, where one child has another parent does not delete the child

# region: ## POST tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read_write,
            **token_payload_roles_admin,
            **token_payload_one_group,
        }
    ],
    indirect=True,
)
async def test_admin_posts_user(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    mock_guards,
    current_user_from_azure_token,
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create the user
    before_time = datetime.now()
    response = await async_client.post(
        "/api/v1/user/",
        json=many_test_azure_users[2],
    )
    after_time = datetime.now()

    assert response.status_code == 201
    created_user = User(**response.json())
    assert created_user.azure_user_id == many_test_azure_users[2]["azure_user_id"]
    assert created_user.azure_tenant_id == many_test_azure_users[2]["azure_tenant_id"]

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time == created_at

    # Verify that the user was created in the database
    assert created_user.id is not None
    db_user = await get_user_by_id(
        Response(),
        created_user.id,
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert db_user is not None
    assert db_user.id is not None
    assert db_user.azure_user_id == uuid.UUID(many_test_azure_users[2]["azure_user_id"])
    assert db_user.azure_tenant_id == uuid.UUID(
        many_test_azure_users[2]["azure_tenant_id"]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read_write,
            **token_payload_roles_admin,
            **token_payload_one_group,
        }
    ],
    indirect=True,
)
async def test_post_user_with_integer_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    mock_guards,
    current_user_from_azure_token,
):
    """Tests posting a integer user_id to user_post endpoint fails"""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create the user
    before_time = datetime.now()
    response = await async_client.post(
        "/api/v1/user/",
        json={**many_test_azure_users[2], "id": 1},
    )
    after_time = datetime.now()

    assert response.status_code == 201
    created_user = User(**response.json())
    assert created_user.azure_user_id == many_test_azure_users[2]["azure_user_id"]
    assert created_user.azure_tenant_id == many_test_azure_users[2]["azure_tenant_id"]

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time == created_at

    # Verify that the user was created in the database
    assert created_user.id is not None
    db_user = await get_user_by_id(
        Response(),
        created_user.id,
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert db_user.id == uuid.UUID(created_user.id)  # type: ignore[arg-type]
    assert db_user.id != 1
    assert db_user.azure_user_id == uuid.UUID(many_test_azure_users[2]["azure_user_id"])
    assert db_user.azure_tenant_id == uuid.UUID(
        many_test_azure_users[2]["azure_tenant_id"]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read_write,
            **token_payload_roles_admin,
            **token_payload_one_group,
        }
    ],
    indirect=True,
)
async def test_post_user_with_uuid_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    mock_guards,
    current_user_from_azure_token,
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload
    test_uuid = str(uuid.uuid4())

    # Make a POST request to create the user
    before_time = datetime.now()
    response = await async_client.post(
        "/api/v1/user/",
        json={**many_test_azure_users[2], "id": test_uuid},
    )
    after_time = datetime.now()

    assert response.status_code == 201
    created_user = User(**response.json())
    assert created_user.azure_user_id == many_test_azure_users[2]["azure_user_id"]
    assert created_user.azure_tenant_id == many_test_azure_users[2]["azure_tenant_id"]

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=created_user.id, current_user=current_user  # type: ignore[arg-type]
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time == created_at

    # Verify that the user was created in the database
    assert created_user.id is not None
    db_user = await get_user_by_id(
        Response(),
        created_user.id,
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert db_user.id == uuid.UUID(created_user.id)  # type: ignore[arg-type]
    assert db_user.id != uuid.UUID(test_uuid)
    assert db_user.azure_user_id == uuid.UUID(many_test_azure_users[2]["azure_user_id"])
    assert db_user.azure_tenant_id == uuid.UUID(
        many_test_azure_users[2]["azure_tenant_id"]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read_write,
            **token_payload_roles_user,
            **token_payload_one_group,
        }
    ],
    indirect=True,
)
async def test_user_posts_user(
    async_client: AsyncClient, app_override_provide_http_token_payload: FastAPI
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create the user
    response = await async_client.post(
        "/api/v1/user/",
        json=many_test_azure_users[0],
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}

    # this would allow other users to create users, which is not allowed - only self-sign-up!:
    # assert response.status_code == 201
    # created_user = User(**response.json())
    # assert created_user.azure_user_id == one_test_user["azure_user_id"]
    # assert created_user.azure_tenant_id == one_test_user["azure_tenant_id"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            # **token_payload_scope_api_read_write,
            **token_payload_scope_api_read,
            **token_payload_roles_admin,
        },
        {
            # **token_payload_scope_api_read_write,
            **token_payload_scope_api_write,
            **token_payload_roles_admin,
        },
        {
            **token_payload_scope_api_read_write,
            # **token_payload_roles_admin,
        },
        {},
    ],
    indirect=True,
)
async def test_post_user_invalid_token(
    async_client: AsyncClient, app_override_provide_http_token_payload: FastAPI
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create the user
    response = await async_client.post(
        "/api/v1/user/",
        json=many_test_azure_users[0],
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_post_user_invites_azure_user(
    async_client: AsyncClient, app_override_provide_http_token_payload: FastAPI
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to invite an azure user
    response = await async_client.post(
        f"/api/v1/user/azure/invite/{str(many_test_azure_users[1]['azure_user_id'])}",
    )

    assert response.status_code == 201
    created_user = User.model_validate(response.json())
    assert created_user.azure_user_id == uuid.UUID(
        many_test_azure_users[1]["azure_user_id"]
    )
    assert created_user.azure_tenant_id == uuid.UUID(config.AZURE_TENANT_ID)
    assert created_user.is_active is False
    assert created_user.id is not None
    assert created_user.user_account is None
    assert created_user.user_profile is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_post_user_invites_azure_user_from_another_tenant(
    async_client: AsyncClient, app_override_provide_http_token_payload: FastAPI
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to invite an azure user
    response = await async_client.post(
        f"/api/v1/user/azure/invite/{many_test_azure_users[1]['azure_user_id']}?azure-tenant-id={many_test_azure_users[1]['azure_tenant_id']}",
    )

    assert response.status_code == 201
    created_user = User(**response.json())
    assert created_user.azure_user_id == many_test_azure_users[1]["azure_user_id"]
    assert created_user.azure_tenant_id == many_test_azure_users[1]["azure_tenant_id"]
    assert created_user.is_active is False
    assert created_user.id is not None
    assert created_user.user_account is None
    assert created_user.user_profile is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user2_read_write],
    indirect=True,
)
async def test_invited_azure_user_self_signup_creates_profile_and_account(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mock_guards,
):
    """Tests the post_user endpoint of the API."""
    _ = app_override_provide_http_token_payload

    # Call function of POST request as user1 to invite an user2:
    created_user = await post_invite_azure_user(
        many_test_azure_users[1]["azure_user_id"],
        many_test_azure_users[1]["azure_tenant_id"],
        token_user1_read_write,
        mock_guards(roles=["User"], scopes=["api.read", "api.write"]),
    )

    assert created_user.azure_user_id == uuid.UUID(
        many_test_azure_users[1]["azure_user_id"]
    )
    assert created_user.azure_tenant_id == uuid.UUID(
        many_test_azure_users[1]["azure_tenant_id"]
    )
    assert created_user.is_active is False
    assert created_user.id is not None
    assert created_user.user_account is None
    assert created_user.user_profile is None

    # Call endpoint GET me to self-sign-up user2:
    response = await async_client.get("/api/v1/user/me")
    assert response.status_code == 201
    user = response.json()
    modelled_response_user = Me(**user)
    assert user["azure_user_id"] == many_test_azure_users[1]["azure_user_id"]
    assert user["azure_tenant_id"] == many_test_azure_users[1]["azure_tenant_id"]
    assert user["is_active"] is True
    assert "id" in user
    assert uuid.UUID(user["id"]) == modelled_response_user.id == created_user.id
    assert "id" in user["user_account"]
    assert user["user_account"]["user_id"] == user["id"]
    assert user["user_account"]["ai_enabled"] is False
    assert "id" in user["user_profile"]
    assert user["user_profile"]["theme_color"] == "#353c6e"
    assert user["user_profile"]["theme_variant"] == ThemeVariants.tonal_spot
    assert user["user_profile"]["contrast"] == 0.0


# endregion: ## POST tests

# region: ## GET tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_groups, token_admin_read],
    # here the admin get's itself => last_accessed_at should change!
    indirect=True,
)
async def test_user_gets_own_user_through_me_endpoint(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:

    await add_one_azure_test_user(0)  # type: ignore[call-arg]

    before_time = datetime.now()
    response = await async_client.get("/api/v1/user/me")
    after_time = datetime.now()

    if "Admin" in mocked_provide_http_token_payload["roles"]:
        assert response.status_code == 201
    else:
        assert response.status_code == 200
    user = response.json()
    modelled_response_user = Me(**user)
    assert user["azure_token_roles"] == mocked_provide_http_token_payload["roles"]
    if "groups" in mocked_provide_http_token_payload:
        assert user["azure_token_groups"] == mocked_provide_http_token_payload["groups"]
        assert len(user["azure_token_groups"]) == len(
            mocked_provide_http_token_payload["groups"]
        )
    assert "id" in user
    assert user["azure_user_id"] == str(mocked_provide_http_token_payload["oid"])
    assert user["azure_tenant_id"] == str(mocked_provide_http_token_payload["tid"])
    assert "id" in user["user_account"]
    assert user["user_account"]["user_id"] == user["id"]
    assert user["user_account"]["ai_enabled"] is False
    assert "id" in user["user_profile"]
    assert user["user_profile"]["theme_color"] == "#353c6e"
    assert user["user_profile"]["theme_variant"] == ThemeVariants.tonal_spot
    assert user["user_profile"]["contrast"] == 0.0

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time >= created_at
    # assert last_accessed_at.status_code == 200  # admin gets a 201 for the creation.


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write_groups],
    # here the admin get's itself => last_accessed_at should change!
    indirect=True,
)
async def test_user_gets_own_user_through_me_endpoint_with_ueber_groups(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_ueber_groups,
    add_one_test_access_policy,
    mocked_provide_http_token_payload,
    current_user_from_azure_token: CurrentUserData,
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = await current_user_from_azure_token(  # type: ignore[call-arg]
        mocked_provide_http_token_payload
    )

    mocked_ueber_groups = await add_many_test_ueber_groups()

    policy = {
        "resource_id": str(mocked_ueber_groups[1].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    response_add_user_to_ueber_group = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[1].id)}/child/{str(current_user.user_id)}"
    )
    assert response_add_user_to_ueber_group.status_code == 201

    response = await async_client.get("/api/v1/user/me")

    assert response.status_code == 200
    user = response.json()
    modelled_user = Me(**user)
    assert modelled_user.azure_token_roles == mocked_provide_http_token_payload["roles"]
    group_uuids = [uuid.UUID(g) for g in mocked_provide_http_token_payload["groups"]]
    if "groups" in mocked_provide_http_token_payload:
        assert modelled_user.azure_token_groups == group_uuids
        assert len(modelled_user.azure_token_groups) == len(  # type: ignore[arg-type]
            mocked_provide_http_token_payload["groups"]
        )
    assert "id" in user
    assert modelled_user.id == current_user.user_id
    assert modelled_user.azure_user_id == uuid.UUID(
        mocked_provide_http_token_payload["oid"]
    )
    assert modelled_user.azure_tenant_id == uuid.UUID(
        mocked_provide_http_token_payload["tid"]
    )
    assert modelled_user.user_account.id is not None  # type: ignore[union-attr]
    assert uuid.UUID(modelled_user.user_account.user_id) == modelled_user.id  # type: ignore[arg-type,union-attr]
    assert modelled_user.user_account.ai_enabled is False  # type: ignore[union-attr]
    assert modelled_user.user_profile is not None
    assert modelled_user.user_profile.theme_color == "#353c6e"
    assert modelled_user.user_profile.theme_variant == ThemeVariants.tonal_spot
    assert modelled_user.user_profile.contrast == 0.0
    assert modelled_user.groups is not None
    assert len(modelled_user.groups) == 1
    assert user["groups"][0]["category"] == "ueber-group"
    assert {"ueber_groups", "sub_groups", "sub_sub_groups"}.isdisjoint(user)
    assert modelled_user.groups[0].id == mocked_ueber_groups[1].id  # type: ignore[attr-defined,index]
    assert modelled_user.groups[0].name == mocked_ueber_groups[1].name  # type: ignore[attr-defined,index]
    assert (
        modelled_user.groups[0].description == mocked_ueber_groups[1].description  # type: ignore[attr-defined,index]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_users(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_azure_test_users: List[User],
):
    """Test GET one user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload

    # adds a user to the database, which is the one to GET:
    users = await add_many_azure_test_users()  # type: ignore[call-arg]

    response = await async_client.get("/api/v1/user/")
    assert response.status_code == 200
    database_users = response.json()
    database_users = sorted(database_users, key=lambda x: x["id"])
    assert len(users) == 5
    assert len(database_users) == 5
    for database_user, user in zip(database_users, users):
        assert "id" in database_user
        assert database_user["azure_user_id"] == str(user.azure_user_id)
        assert database_user["azure_tenant_id"] == str(user.azure_tenant_id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_scope_api_read,
            **token_payload_roles_user,
        }
    ],
    indirect=True,
)
async def test_user_gets_users(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_azure_test_users: List[User],
):
    """Test GET all users"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload

    # adds users to the database
    await add_many_azure_test_users()  # type: ignore[call-arg]

    response = await async_client.get("/api/v1/user/")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
async def test_get_users_without_token(
    async_client: AsyncClient,
    add_many_azure_test_users: List[User],
):
    """Test GET one user"""
    await add_many_azure_test_users()  # type: ignore[call-arg]

    response = await async_client.get("/api/v1/user/")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        # token_user1_read,
        # token_user1_read_write,
        token_user2_read,
        token_user2_read_write,
    ],
    indirect=True,
)
async def test_user_gets_user_by_azure_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(4)  # type: ignore[call-arg]
    # the accessing user:
    accessing_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policy = {
        "resource_id": str(user_in_database.id),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    groups_for_user_in_database = many_test_azure_users[4]["groups"]
    for group_id in groups_for_user_in_database:
        policy = {
            "resource_id": str(group_id),
            "identity_id": str(accessing_user.user_id),
            "action": Action.read,
        }
        await add_one_test_access_policy(policy)

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    after_time = datetime.now()
    assert response.status_code == 200
    response_user = response.json()

    modelled_response_user = UserRead(**response_user)

    assert modelled_response_user.id is not None
    assert modelled_response_user.azure_user_id == user_in_database.azure_user_id
    assert modelled_response_user.azure_tenant_id == user_in_database.azure_tenant_id
    assert len(modelled_response_user.azure_groups) == 3  # type: ignore[arg-type]
    assert "user_account" not in response_user
    assert "user_profile" not in response_user

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        # token_user1_read,
        # token_user1_read_write,
        token_user1_read_write_groups,
    ],
    indirect=True,
)
async def test_user_gets_user_by_azure_user_id_with_common_groups(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(4)  # type: ignore[call-arg]
    # the accessing user:
    accessing_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policy = {
        "resource_id": str(user_in_database.id),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    groups_for_user_in_database = many_test_azure_users[4]["groups"]
    policy_group0 = {
        "resource_id": str(groups_for_user_in_database[0]),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy_group0)
    policy_group2 = {
        "resource_id": str(groups_for_user_in_database[2]),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy_group2)

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    after_time = datetime.now()
    assert response.status_code == 200
    response_user = response.json()

    modelled_response_user = UserRead(**response_user)

    assert modelled_response_user.id is not None
    assert modelled_response_user.azure_user_id == user_in_database.azure_user_id
    assert modelled_response_user.azure_tenant_id == user_in_database.azure_tenant_id
    assert not hasattr(modelled_response_user, "user_account")
    assert not hasattr(modelled_response_user, "user_profile")
    assert len(modelled_response_user.azure_groups) == 3  # type: ignore[arg-type]

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user2_read,
        token_user2_read_write,
    ],
    indirect=True,
)
async def test_user_gets_user_by_azure_user_id_with_partial_access_to_other_users_groups(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(0)  # type: ignore[call-arg]
    # the accessing user:
    accessing_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policy = {
        "resource_id": str(user_in_database.id),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    groups_for_user_in_database = [
        many_test_azure_users[0]["groups"][0],
        many_test_azure_users[0]["groups"][2],
    ]
    for group_id in groups_for_user_in_database:
        policy = {
            "resource_id": str(group_id),
            "identity_id": str(accessing_user.user_id),
            "action": Action.read,
        }
        await add_one_test_access_policy(policy)

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    after_time = datetime.now()
    assert response.status_code == 200
    response_user = response.json()

    modelled_response_user = UserRead(**response_user)

    assert modelled_response_user.id is not None
    assert modelled_response_user.azure_user_id == user_in_database.azure_user_id
    assert modelled_response_user.azure_tenant_id == user_in_database.azure_tenant_id
    assert not hasattr(modelled_response_user, "user_account")
    assert not hasattr(modelled_response_user, "user_profile")
    assert len(modelled_response_user.azure_groups) == 2  # type: ignore[arg-type]
    modelled_response_user.azure_groups = sorted(  # type: ignore[call-arg]
        modelled_response_user.azure_groups, key=lambda x: x.id  # type: ignore[arg-type]
    )

    response_group_ids = {group.id for group in modelled_response_user.azure_groups}  # type: ignore[union-attr]

    assert all(
        uuid.UUID(group_id) in response_group_ids
        for group_id in groups_for_user_in_database
    )

    # assert modelled_response_user.azure_groups[0].id == uuid.UUID(
    #     groups_for_user_in_database[0]
    # )
    # assert modelled_response_user.azure_groups[1].id == uuid.UUID(
    #     groups_for_user_in_database[1]
    # )

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user2_read,
        token_user2_read_write,
    ],
    indirect=True,
)
async def test_user_gets_user_by_azure_user_id_with_no_access_to_other_users_groups(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(0)  # type: ignore[call-arg]
    # the accessing user:
    accessing_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policy = {
        "resource_id": str(user_in_database.id),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    after_time = datetime.now()
    assert response.status_code == 200
    response_user = response.json()

    modelled_response_user = UserRead(**response_user)

    assert modelled_response_user.id is not None
    assert modelled_response_user.azure_user_id == user_in_database.azure_user_id
    assert modelled_response_user.azure_tenant_id == user_in_database.azure_tenant_id
    assert len(modelled_response_user.azure_groups) == 0  # type: ignore[arg-type]

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_user_by_azure_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[UserRead],
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    user_in_database = await add_one_azure_test_user(1)  # type: ignore[call-arg]

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    after_time = datetime.now()
    assert response.status_code == 200
    response_user = response.json()
    modelled_response_user = UserRead(**response_user)
    assert "id" in response_user
    assert response_user["azure_user_id"] == str(user_in_database.azure_user_id)
    assert response_user["azure_tenant_id"] == str(user_in_database.azure_tenant_id)
    assert len(response_user["azure_groups"]) == 3

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_user_gets_another_user_by_azure_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[UserRead],
):
    """Test a user GETs it's own user id from it's linked azure user account"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(2)  # type: ignore[call-arg]

    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_database.azure_user_id)}"
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "User not found"


@pytest.mark.anyio
async def test_get_user_by_azure_id_without_token(
    async_client: AsyncClient,
    add_one_azure_test_user: List[User],
):
    """Test GET one user"""
    user_in_db = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    response = await async_client.get(
        f"/api/v1/user/azure/{str(user_in_db.azure_user_id)}"
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_groups, token_admin_read],
    # here the admin get's itself => last_accessed_at should change!
    indirect=True,
)
async def test_user_gets_user_by_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    # the target user:
    user_in_database = await add_one_azure_test_user(1)  # type: ignore[call-arg]
    # the accessing user:
    accessing_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    groups_for_user_in_database = many_test_azure_users[1]["groups"]
    policy_non_common_group = {
        "resource_id": str(groups_for_user_in_database[1]),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy_non_common_group)

    policy = {
        "resource_id": str(user_in_database.id),
        "identity_id": str(accessing_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    before_time = datetime.now()
    response = await async_client.get(f"/api/v1/user/{str(user_in_database.id)}")
    after_time = datetime.now()

    assert response.status_code == 200
    user = response.json()
    modelled_response_user = UserRead(**user)
    assert "id" in user
    assert user["azure_user_id"] == str(modelled_response_user.azure_user_id)
    assert user["azure_tenant_id"] == str(modelled_response_user.azure_tenant_id)
    assert len(user["azure_groups"]) == 3
    assert all("is_active" not in group for group in user["azure_groups"])
    assert not hasattr(modelled_response_user, "user_account")
    assert not hasattr(modelled_response_user, "user_profile")

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_user_by_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[UserRead],
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    user_in_database = await add_one_azure_test_user(1)  # type: ignore[call-arg]

    before_time = datetime.now()
    response = await async_client.get(f"/api/v1/user/{str(user_in_database.id)}")
    after_time = datetime.now()

    assert response.status_code == 200
    user = response.json()
    modelled_response_user = UserRead(**user)
    assert "id" in user
    assert user["azure_user_id"] == str(user_in_database.azure_user_id)
    assert user["azure_tenant_id"] == str(user_in_database.azure_tenant_id)
    assert "is_active" in user
    assert len(user["azure_groups"]) == 3
    assert all("is_active" not in group for group in user["azure_groups"])

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=modelled_response_user.id,
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=1)
    assert created_at < after_time + timedelta(seconds=1)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_user_gets_another_user_by_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[UserRead],
):
    """Test a user GETs it's another user id by its user id."""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    user_in_database = await add_one_azure_test_user(1)  # type: ignore[call-arg]

    response = await async_client.get(f"/api/v1/user/{str(user_in_database.id)}")
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "User not found."
    # assert response.text == '{"detail":"Access denied"}'


@pytest.mark.anyio
async def test_get_user_by_id_without_token(
    async_client: AsyncClient, add_one_azure_test_user: List[User], mock_guards
):
    """Test GET one user"""
    user_in_db = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    response = await async_client.get(f"/api/v1/user/azure/{str(user_in_db.id)}")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            # missing scope_api_read
            **token_payload_roles_user,
            **token_payload_user_id,
            **token_payload_tenant_id,
        },
        # {
        #     ## Hmmm - user does not need to have a role to read itself
        #     # enabling this would mean that the all users need to be added in Azure Entra AD
        #     **token_payload_scope_api_read,
        #     # missing roles_user
        #     **token_payload_user_id,
        #     **token_payload_tenant_id,
        # },
    ],
    indirect=True,
)
async def test_get_user_by_id_with_missing_scope(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    user_in_database = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    response = await async_client.get(f"/api/v1/user/{str(user_in_database.id)}")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_scope_api_read,
            **token_payload_roles_user,
            # missing user_id
            **token_payload_tenant_id,
        },
        {
            **token_payload_scope_api_read,
            **token_payload_roles_user,
            **token_payload_user_id,
            # missing tenant_id
        },
    ],
    indirect=True,
)
async def test_get_user_by_id_invalid_token(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
):
    """Test a user GETs it's own user by id"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    user_in_database = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    response = await async_client.get(f"/api/v1/user/{str(user_in_database.id)}")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


# endregion: ## GET tests

# region: ## PUT tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_put_user(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    response = await async_client.get(f"/api/v1/user/{str(current_user.user_id)}")

    assert response.status_code == 200
    user = response.json()
    original_user = UserRead(**user)
    assert original_user.id is not None
    assert original_user.id == current_user.user_id
    assert not hasattr(original_user, "user_account")
    assert not hasattr(original_user, "user_profile")
    assert original_user.is_active is True

    # Make a PUT request to update the user
    response = await async_client.put(
        f"/api/v1/user/{str(current_user.user_id)}",
        json={"is_active": False},
    )
    assert response.status_code == 200
    updated_user = User(**response.json())
    assert updated_user.is_active is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_own_user_account(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_account": {"ai_enabled": True},
        },
    )
    assert response.status_code == 200
    updated_user = Me(**response.json())
    assert updated_user.user_account.ai_enabled is True  # type: ignore[union-attr]

    response_read = await async_client.get("/api/v1/user/me")

    assert response_read.status_code == 200
    user = response_read.json()

    assert user["azure_token_roles"] == mocked_provide_http_token_payload["roles"]
    if "groups" in mocked_provide_http_token_payload:
        assert user["azure_token_groups"] == mocked_provide_http_token_payload["groups"]
        assert len(user["azure_token_groups"]) == len(
            mocked_provide_http_token_payload["groups"]
        )
    assert "id" in user
    assert user["azure_user_id"] == str(mocked_provide_http_token_payload["oid"])
    assert user["azure_tenant_id"] == str(mocked_provide_http_token_payload["tid"])
    assert "id" in user["user_account"]
    assert user["user_account"]["user_id"] == user["id"]
    assert user["user_account"]["ai_enabled"] is True
    assert "id" in user["user_profile"]
    assert user["user_profile"]["theme_color"] == "#353c6e"
    assert user["user_profile"]["theme_variant"] == ThemeVariants.tonal_spot
    assert user["user_profile"]["contrast"] == 0.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_own_user_profile(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769CDF",
                "theme_variant": "Vibrant",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 200
    updated_user = Me(**response.json())
    assert updated_user.user_profile.theme_color == "#769CDF"  # type: ignore[union-attr]
    assert updated_user.user_profile.theme_variant == ThemeVariants.vibrant  # type: ignore[union-attr]
    assert updated_user.user_profile.contrast == 1.0  # type: ignore[union-attr]

    response_read = await async_client.get("/api/v1/user/me")

    assert response_read.status_code == 200
    user = response_read.json()

    assert user["azure_token_roles"] == mocked_provide_http_token_payload["roles"]
    if "groups" in mocked_provide_http_token_payload:
        assert user["azure_token_groups"] == mocked_provide_http_token_payload["groups"]
        assert len(user["azure_token_groups"]) == len(
            mocked_provide_http_token_payload["groups"]
        )
    assert "id" in user
    assert user["azure_user_id"] == str(mocked_provide_http_token_payload["oid"])
    assert user["azure_tenant_id"] == str(mocked_provide_http_token_payload["tid"])
    assert "id" in user["user_account"]
    assert user["user_account"]["user_id"] == user["id"]
    assert user["user_account"]["ai_enabled"] is False
    assert "id" in user["user_profile"]
    assert user["user_profile"]["theme_color"] == "#769CDF"
    assert user["user_profile"]["theme_variant"] == ThemeVariants.vibrant
    assert user["user_profile"]["contrast"] == 1.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_own_user_account_and_profile(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_account": {"ai_enabled": True},
            "user_profile": {
                "theme_color": "#769CDF",
                "theme_variant": "Vibrant",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 200
    updated_user = Me(**response.json())
    assert updated_user.user_account.ai_enabled is True  # type: ignore[union-attr]
    assert updated_user.user_profile.theme_color == "#769CDF"  # type: ignore[union-attr]
    assert updated_user.user_profile.theme_variant == ThemeVariants.vibrant  # type: ignore[union-attr]
    assert updated_user.user_profile.contrast == 1.0  # type: ignore[union-attr]

    response_read = await async_client.get("/api/v1/user/me")

    assert response_read.status_code == 200
    user = response_read.json()

    assert user["azure_token_roles"] == mocked_provide_http_token_payload["roles"]
    if "groups" in mocked_provide_http_token_payload:
        assert user["azure_token_groups"] == mocked_provide_http_token_payload["groups"]
        assert len(user["azure_token_groups"]) == len(
            mocked_provide_http_token_payload["groups"]
        )
    assert "id" in user
    assert user["azure_user_id"] == str(mocked_provide_http_token_payload["oid"])
    assert user["azure_tenant_id"] == str(mocked_provide_http_token_payload["tid"])
    assert "id" in user["user_account"]
    assert user["user_account"]["user_id"] == user["id"]
    assert user["user_account"]["ai_enabled"] is True
    assert "id" in user["user_profile"]
    assert user["user_profile"]["theme_color"] == "#769CDF"
    assert user["user_profile"]["theme_variant"] == ThemeVariants.vibrant
    assert user["user_profile"]["contrast"] == 1.0


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_with_missing_hashtag_in_color(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "769CDF",
                "theme_variant": "Vibrant",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_with_short_color(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests put user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769C",
                "theme_variant": "Vibrant",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_with_wrong_color(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769CXY",
                "theme_variant": "Vibrant",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_with_wrong_theme(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769CDF",
                "theme_variant": "SomeTheme",
                "contrast": 1.0,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_contrast_too_low(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests put user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769CDF",
                "contrast": -3.0,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_user_profile_contrast_too_high(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    current_user = current_test_user

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.user_id),
            "user_profile": {
                "theme_color": "#769CDF",
                "contrast": 6.2,
            },
        },
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["detail"][0]["loc"][:2] == ["body", "user_profile"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_other_users_user_account(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    _ = current_test_user
    other_user = await add_one_azure_test_user(2)

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(other_user.id),
            "user_account": {"ai_enabled": True},
        },
    )
    assert response.status_code == 403
    payload = response.json()
    assert payload["detail"] == "Forbidden."


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_other_users_user_profile(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user,
    current_test_user,
):
    """Tests PUT user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    _ = current_test_user
    other_user = await add_one_azure_test_user(2)

    # Make a PUT request to update the user
    response = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(other_user.id),
            "user_profile": {"contrast": 0.5},
        },
    )
    assert response.status_code == 403
    payload = response.json()
    assert payload["detail"] == "Forbidden."


# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_user1_read_write],
#     indirect=True,
# )
# async def test_user_put_user(
#     async_client: AsyncClient,
#     app_override_provide_http_token_payload: FastAPI,
#     add_one_azure_test_user: List[User],
#     mock_guards,
# ):
#     """Tests put user endpoint"""

#     # mocks the access token:
#     app_override_provide_http_token_payload
#     existing_user = await add_one_azure_test_user(0)

#     existing_db_user = await get_user_by_id(
#         str(existing_user.id), token_admin_read, mock_guards(roles=["User"])
#     )
#     assert existing_db_user.is_active is True

#     # Make a PUT request to update the user
#     response = await async_client.put(
#         f"/api/v1/user/{str(existing_user.id)}",
#         json={"is_active": False},
#     )
#     assert response.status_code == 401
#     assert response.json() == {"detail": "Invalid token."}


# TBD: write tests for reactivating an inactive user and make sure that the user keeps its old user_account and user_profile


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_disabled_user_cannot_reactivate_and_keeps_old_profile(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    mock_guards,
):
    """Test a admin updates a user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload

    # access get me endpoint
    response_me = await async_client.get("/api/v1/user/me")
    assert response_me.status_code == 201
    current_user = Me(**response_me.json())
    assert current_user is not None
    assert current_user.id is not None
    assert current_user.is_active is True
    assert current_user.azure_user_id == uuid.UUID(
        mocked_provide_http_token_payload["oid"]
    )
    assert current_user.azure_tenant_id == uuid.UUID(
        mocked_provide_http_token_payload["tid"]
    )
    assert current_user.azure_token_roles == mocked_provide_http_token_payload["roles"]
    assert current_user.user_account.ai_enabled is False  # type: ignore[union-attr]
    assert current_user.user_profile.theme_color == "#353c6e"  # type: ignore[union-attr]
    assert current_user.user_profile.theme_variant == ThemeVariants.tonal_spot  # type: ignore[union-attr]
    assert current_user.user_profile.contrast == 0.0  # type: ignore[union-attr]

    # deactivate self
    response_deactivate = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": str(current_user.id),
            "is_active": False,
            "user_profile": {"theme_color": "#B0FA22"},
            "user_account": {"ai_enabled": True},
        },
    )
    assert response_deactivate.status_code == 200
    deactivated_user = User(**response_deactivate.json())
    assert deactivated_user.is_active is False

    # Signing in cannot reactivate an initialized disabled account.
    response_reactivate = await async_client.get("/api/v1/user/me")
    assert response_reactivate.status_code == 401
    async with UserCRUD() as crud:
        stored = await crud.session.get(User, current_user.id)
        assert stored is not None
        assert stored.is_active is False
        assert stored.user_account is not None
        assert stored.user_profile is not None
        assert stored.user_account.ai_enabled is True
        assert stored.user_profile.theme_color == "#B0FA22"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_put_user_from_admin(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    mock_guards,
):
    """Test a admin updates a user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(2)  # type: ignore[call-arg]

    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.is_active is True

    # Make a PUT request to update the user
    response = await async_client.put(
        f"/api/v1/user/{str(existing_user.id)}",
        json={"is_active": True},
    )
    assert response.status_code == 200
    updated_user = User(**response.json())
    assert updated_user.is_active is True

    # Verify that the user was updated in the database
    before_time = datetime.now()
    response = await async_client.get(f"/api/v1/user/{str(existing_user.id)}")
    after_time = datetime.now()
    content = response.json()
    db_user = User(**content)
    assert db_user is not None
    assert db_user.is_active is True

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=2)
    assert created_at < after_time + timedelta(seconds=2)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    # refactored into: updating a user needs Admin roles
    indirect=True,
)
async def test_put_user_with_integer_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    mock_guards,
):
    """Tests put user endpoint"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(0)  # type: ignore[call-arg]
    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.is_active is True

    # Make a PUT request to update the user
    before_time = datetime.now()
    response = await async_client.put(
        f"/api/v1/user/{str(existing_user.id)}",
        json={"is_active": False, "id": 1},
    )
    after_time = datetime.now()
    assert response.status_code == 200
    updated_user = User(**response.json())
    assert updated_user.is_active is False

    # Verify that the user was updated in the database
    response = await async_client.get(f"/api/v1/user/{str(existing_user.id)}")
    content = response.json()
    db_user = User.model_validate(content)
    assert db_user is not None
    assert db_user.is_active is False
    assert db_user.id != 1
    assert db_user.id == existing_user.id

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(
        seconds=3
    )  # TBD: set back to 2 seconds: 3, due to extremly slow localhost,
    assert created_at < after_time + timedelta(
        seconds=3
    )  # TBD: set back to 2 seconds: 3, dur to extremly slow localhost
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    # refactored into: updating a user needs Admin roles
    indirect=True,
)
async def test_admin_put_user_with_uuid_user_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    mock_guards,
):
    """Tests put user endpoint"""

    test_uuid = str(uuid.uuid4())

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.is_active is True

    # Make a PUT request to update the user
    response = await async_client.put(
        f"/api/v1/user/{str(existing_user.id)}",
        json={"is_active": False, "id": test_uuid},
    )
    assert response.status_code == 200
    updated_user = User(**response.json())
    assert updated_user.is_active is False

    # Verify that the user was updated in the database
    before_time = datetime.now()
    response = await async_client.get(f"/api/v1/user/{str(existing_user.id)}")
    after_time = datetime.now()
    content = response.json()
    db_user = User.model_validate(content)
    assert db_user is not None
    assert db_user.is_active is False
    assert db_user.id != uuid.UUID(test_uuid)

    async with AccessLoggingCRUD() as crud:
        created_at = await crud.read_resource_created_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )
        last_accessed_at = await crud.read_resource_last_accessed_at(
            resource_id=db_user.id,  # type: ignore[arg-type]
            current_user=CurrentUserData(**current_user_data_admin),
        )

    assert created_at > before_time - timedelta(seconds=2)
    assert created_at < after_time + timedelta(seconds=2)
    assert last_accessed_at.time > created_at
    assert last_accessed_at.status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_write,
            **token_payload_roles_admin,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read,
            **token_payload_roles_admin,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_write,
            **token_payload_roles_user,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read,
            **token_payload_roles_user,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
        },
    ],
    indirect=True,
)
async def test_put_user_invalid_token(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: Callable[[int], Awaitable[UserRead]],
    mock_guards,
):
    """Test a admin updates a user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(0)
    assert existing_user.id is not None

    existing_db_user = await get_user_by_id(
        Response(),
        existing_user.id,
        token_admin_read,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True

    # Make a PUT request to update the user
    response = await async_client.put(
        f"/api/v1/user/{str(existing_user.id)}",
        json={"is_active": False},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_puts_another_user(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: Callable[[int], Awaitable[UserRead]],
    mock_guards,
):
    """Test a admin updates a user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(1)
    assert existing_user.id is not None

    existing_db_user = await get_user_by_id(
        Response(),
        existing_user.id,
        token_admin_read,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert existing_db_user.is_active is True

    # Make a PUT request to update the user
    response = await async_client.put(
        f"/api/v1/user/{str(existing_user.id)}",
        json={"is_active": False},
        # json={"azure_user_id": str(existing_user.azure_user_id), "is_active": False},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "User not updated."}


# endregion: ## PUT tests

# region: ## DELETE tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_deletes_itself(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: Callable[[int], Awaitable[UserRead]],
    mock_guards,
):
    """Test user deletes itself"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(0)
    assert existing_user.id is not None
    existing_db_user = await get_user_by_id(
        Response(),
        existing_user.id,
        token_admin_read,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True

    # Make a DELETE request to update the user
    response = await async_client.delete(
        f"/api/v1/user/{str(existing_user.id)}",
    )
    assert response.status_code == 200

    # Verify that the user was deleted in the database
    response = await async_client.get(f"/api/v1/user/{str(existing_user.id)}")
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "User not found."
    # assert response.text == '{"detail":"Access denied"}'

    async with await get_async_session() as session:
        accounts = await session.exec(
            select(UserAccount).where(UserAccount.user_id == existing_user.id)
        )
        assert accounts.all() == []

        profiles = await session.exec(
            select(UserProfile).where(UserProfile.user_id == existing_user.id)
        )
        assert profiles.all() == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_deletes_user(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    mocked_provide_http_token_payload,
    mock_guards,
):
    """Test admin deletes a user"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        mocked_provide_http_token_payload,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True

    # Make a DELETE request to update the user
    response = await async_client.delete(
        f"/api/v1/user/{str(existing_user.id)}",
    )
    assert response.status_code == 200

    # Verify that the user was deleted in the database
    response = await async_client.get(f"/api/v1/user/{str(existing_user.id)}")
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "User not found."


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_write,
            **token_payload_roles_admin,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_scope_api_read,
            **token_payload_roles_admin,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
            **token_payload_roles_admin,
        },
        {
            **token_payload_user_id,
            **token_payload_tenant_id,
        },
    ],
    indirect=True,
)
async def test_delete_user_invalid_token(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: User,
    mock_guards,
):
    """Test deleting a user with invalid token fails"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(2)  # type: ignore[call-arg]

    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        token_admin_read,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True

    # Make a DELETE request to update the user
    response = await async_client.delete(
        f"/api/v1/user/{str(existing_user.id)}",
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}

    # check if user is still there:
    existing_db_user = await get_user_by_id(
        Response(),
        str(existing_user.id),  # type: ignore[arg-type]
        token_admin_read,
        mock_guards(roles=["User"]),
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    # TBD: use user2 here somewhere?
    [token_user1_read_write],
    indirect=True,
)
async def test_user_deletes_another_user(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: Callable[[int], Awaitable[UserRead]],
    mock_guards,
):
    """Test delete another user fails"""

    # mocks the access token:
    _ = app_override_provide_http_token_payload
    existing_user = await add_one_azure_test_user(2)
    assert existing_user.id is not None

    existing_db_user = await get_user_by_id(
        Response(),
        existing_user.id,
        token_admin_read,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True

    # Make a DELETE request to update the user
    response = await async_client.delete(
        f"/api/v1/user/{str(existing_user.id)}",
    )
    assert response.status_code == 404
    assert response.text == '{"detail":"User not deleted."}'

    # check if user is still there:
    existing_db_user = await get_user_by_id(
        Response(),
        existing_user.id,
        token_admin_read,
        mock_guards(roles=["User"]),  # type: ignore[arg-type]
    )
    assert existing_db_user.azure_user_id == existing_user.azure_user_id
    assert existing_db_user.id is not None
    assert existing_db_user.is_active is True


# endregion: ## DELETE tests

# region: Ueber Group tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_all_ueber_group_endpoints(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_ueber_groups,
):
    """Tests the ueber_group endpoints of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create the ueber-group
    response = await async_client.post(
        "/api/v1/group/",
        json=many_test_ueber_groups[0],
    )

    assert response.status_code == 201
    created_ueber_group = Group(**response.json())
    assert created_ueber_group.id is not None
    assert response.json()["category"] == "ueber-group"
    assert created_ueber_group.name == many_test_ueber_groups[0]["name"]  # type: ignore[attr-defined]
    assert created_ueber_group.description == many_test_ueber_groups[0]["description"]  # type: ignore[attr-defined]

    # add some more ueber groups:
    # note: the first one is going to be double with different id's
    mocked_ueber_groups = await add_many_test_ueber_groups(
        mocked_provide_http_token_payload
    )
    created_ueber_group.id = uuid.UUID(created_ueber_group.id)  # type: ignore[arg-type]
    expected_ueber_groups = [created_ueber_group] + mocked_ueber_groups
    expected_ueber_groups = sorted(expected_ueber_groups, key=lambda x: x.id)

    # Make a GET request to get all ueber-groups
    response = await async_client.get(
        "/api/v1/group/",
    )
    assert response.status_code == 200
    read_ueber_groups = response.json()
    assert len(read_ueber_groups) == len(expected_ueber_groups)
    for read_child, expected_child in zip(read_ueber_groups, expected_ueber_groups):
        modelled_ueber_group = GroupRead(**read_child)
        assert read_child["category"] == "ueber-group"
        assert modelled_ueber_group.id == expected_child.id  # type: ignore[attr-defined]
        assert modelled_ueber_group.name == expected_child.name  # type: ignore[attr-defined]
        assert modelled_ueber_group.description == expected_child.description  # type: ignore[attr-defined]

    snapshot_response = await async_client.get("/api/v1/group/snapshot")
    assert snapshot_response.status_code == 200
    assert snapshot_response.headers["X-Entity-Cursor"].isdigit()
    assert {item["id"] for item in snapshot_response.json()} == {
        str(group.id) for group in expected_ueber_groups
    }

    # Make a GET request to get one ueber-group by id
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[2].id)}",
    )
    assert response.status_code == 200
    read_ueber_group = response.json()
    modelled_ueber_group = GroupRead(**read_ueber_group)
    assert modelled_ueber_group.id == mocked_ueber_groups[2].id  # type: ignore[attr-defined]
    assert modelled_ueber_group.name == mocked_ueber_groups[2].name  # type: ignore[attr-defined]
    assert modelled_ueber_group.description == mocked_ueber_groups[2].description  # type: ignore[attr-defined]

    # Make a PUT request to update one ueber-group
    new_data = {"name": "The updated title of a child."}

    response = await async_client.put(
        f"/api/v1/group/{str(mocked_ueber_groups[1].id)}",
        json=new_data,
    )
    assert response.status_code == 200
    read_ueber_group = response.json()
    modelled_ueber_group = GroupRead(**read_ueber_group)
    assert modelled_ueber_group.id == mocked_ueber_groups[1].id  # type: ignore[attr-defined]
    assert modelled_ueber_group.name == new_data["name"]  # type: ignore[attr-defined]
    assert modelled_ueber_group.description == mocked_ueber_groups[1].description  # type: ignore[attr-defined]

    # Make a DELETE request to delete one ueber-group
    response = await async_client.delete(
        f"/api/v1/group/{str(mocked_ueber_groups[0].id)}",
    )
    assert response.status_code == 200

    # Make a GET request to get deleted ueber-group by id fails
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[0].id)}",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Group not found."}


# endregion: Ueber Group tests


# region: Group tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_all_group_endpoints(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    access_to_one_parent,
    add_many_test_groups,
):
    """Tests the group endpoints of the API."""
    _ = app_override_provide_http_token_payload

    # Make a POST request to create a standalone group
    response = await async_client.post(
        "/api/v1/group/",
        json=many_test_groups[0],
    )

    parent_identity_id = await access_to_one_parent(Group)

    assert response.status_code == 201
    created_group = Group(**response.json())
    assert created_group.id is not None
    assert response.json()["category"] == "group"
    assert created_group.name == many_test_groups[0]["name"]  # type: ignore[attr-defined]
    assert created_group.description == many_test_groups[0]["description"]  # type: ignore[attr-defined]

    # Make a POST request to create a group as child of existing ueber-group
    response = await async_client.post(
        f"/api/v1/group/?parent-id={parent_identity_id}&inherit=true",
        json=many_test_groups[0],
    )

    assert response.status_code == 201
    created_group_as_child = Group(**response.json())
    assert created_group_as_child.id is not None
    assert response.json()["category"] == "group"
    assert created_group_as_child.name == many_test_groups[0]["name"]  # type: ignore[attr-defined]
    assert created_group_as_child.description == many_test_groups[0]["description"]  # type: ignore[attr-defined]

    # add some more groups:
    # note: the first one is going to be double with different id's
    mocked_groups = await add_many_test_groups(mocked_provide_http_token_payload)
    created_group.id = uuid.UUID(created_group.id)  # type: ignore[arg-type]
    created_group_as_child.id = uuid.UUID(created_group_as_child.id)  # type: ignore[arg-type]
    expected_groups = [created_group, created_group_as_child] + mocked_groups
    expected_groups = sorted(expected_groups, key=lambda x: x.id)

    # Make a GET request to get all groups
    response = await async_client.get(
        "/api/v1/group/",
    )
    assert response.status_code == 200
    read_groups = response.json()
    assert len(read_groups) == len(expected_groups)
    for read_child, expected_child in zip(read_groups, expected_groups):
        modelled_group = GroupRead(**read_child)
        assert read_child["category"] == "group"
        assert modelled_group.id == expected_child.id  # type: ignore[attr-defined]
        assert modelled_group.name == expected_child.name  # type: ignore[attr-defined]
        assert modelled_group.description == expected_child.description  # type: ignore[attr-defined]

    snapshot_response = await async_client.get("/api/v1/group/snapshot")
    assert snapshot_response.status_code == 200
    assert snapshot_response.headers["X-Entity-Cursor"].isdigit()
    assert {item["id"] for item in snapshot_response.json()} == {
        str(group.id) for group in expected_groups
    }

    # Make a GET request to get one group by id
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_groups[2].id)}",
    )
    assert response.status_code == 200
    read_group = response.json()
    modelled_group = GroupRead(**read_group)
    assert modelled_group.id == mocked_groups[2].id  # type: ignore[attr-defined]
    assert modelled_group.name == mocked_groups[2].name  # type: ignore[attr-defined]
    assert modelled_group.description == mocked_groups[2].description  # type: ignore[attr-defined]

    # Make a PUT request to update one group
    new_data = {"name": "The updated title of a child."}

    response = await async_client.put(
        f"/api/v1/group/{str(mocked_groups[1].id)}",
        json=new_data,
    )
    assert response.status_code == 200
    read_group = response.json()
    modelled_group = GroupRead(**read_group)
    assert modelled_group.id == mocked_groups[1].id  # type: ignore[attr-defined]
    assert modelled_group.name == new_data["name"]  # type: ignore[attr-defined]
    assert modelled_group.description == mocked_groups[1].description  # type: ignore[attr-defined]

    # Make a DELETE request to delete one group
    response = await async_client.delete(
        f"/api/v1/group/{str(mocked_groups[0].id)}",
    )
    assert response.status_code == 200

    # Make a GET request to get deleted group by id fails
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_groups[0].id)}",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Group not found."}


# endregion: Group tests

# region: Sub Group tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_all_sub_group_endpoints(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    access_to_one_parent,
    mocked_provide_http_token_payload,
    add_many_test_sub_groups,
):
    """Tests the sub_group endpoints of the API."""
    _ = app_override_provide_http_token_payload

    parent_identity_id = await access_to_one_parent(Group)

    # Make a POST request to create the sub-group
    response = await async_client.post(
        f"/api/v1/group/?parent-id={parent_identity_id}&inherit=true",
        json=many_test_sub_groups[0],
    )
    # Addition for standalone sub-groups:
    # response = await async_client.post(
    #     "/api/v1/group/",
    #     json=many_test_sub_groups[0],
    # )

    assert response.status_code == 201
    created_sub_group = Group(**response.json())
    assert created_sub_group.id is not None
    assert response.json()["category"] == "sub-group"
    assert created_sub_group.name == many_test_sub_groups[0]["name"]  # type: ignore[attr-defined]
    assert created_sub_group.description == many_test_sub_groups[0]["description"]  # type: ignore[attr-defined]

    # add some more sub groups:
    # note: the first one is going to be double with different id's
    mocked_sub_groups = await add_many_test_sub_groups(
        mocked_provide_http_token_payload
    )
    created_sub_group.id = uuid.UUID(created_sub_group.id)  # type: ignore[arg-type]
    expected_sub_groups = [created_sub_group] + mocked_sub_groups
    expected_sub_groups = sorted(expected_sub_groups, key=lambda x: x.id)

    # Make a GET request to get all sub-groups
    response = await async_client.get(
        "/api/v1/group/",
    )
    assert response.status_code == 200
    read_sub_groups = response.json()
    assert len(read_sub_groups) == len(expected_sub_groups)
    for read_child, expected_child in zip(read_sub_groups, expected_sub_groups):
        modelled_sub_group = GroupRead(**read_child)
        assert read_child["category"] == "sub-group"
        assert modelled_sub_group.id == expected_child.id  # type: ignore[attr-defined]
        assert modelled_sub_group.name == expected_child.name  # type: ignore[attr-defined]
        assert modelled_sub_group.description == expected_child.description  # type: ignore[attr-defined]

    snapshot_response = await async_client.get("/api/v1/group/snapshot")
    assert snapshot_response.status_code == 200
    assert snapshot_response.headers["X-Entity-Cursor"].isdigit()
    assert {item["id"] for item in snapshot_response.json()} == {
        str(group.id) for group in expected_sub_groups
    }

    # Make a GET request to get one sub-group by id
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_groups[2].id)}",
    )
    assert response.status_code == 200
    read_sub_group = response.json()
    modelled_sub_group = GroupRead(**read_sub_group)
    assert modelled_sub_group.id == mocked_sub_groups[2].id  # type: ignore[attr-defined]
    assert modelled_sub_group.name == mocked_sub_groups[2].name  # type: ignore[attr-defined]
    assert modelled_sub_group.description == mocked_sub_groups[2].description  # type: ignore[attr-defined]

    # Make a PUT request to update one sub-group
    new_data = {"name": "The updated title of a child."}

    response = await async_client.put(
        f"/api/v1/group/{str(mocked_sub_groups[1].id)}",
        json=new_data,
    )
    assert response.status_code == 200
    read_sub_group = response.json()
    modelled_sub_group = GroupRead(**read_sub_group)
    assert modelled_sub_group.id == mocked_sub_groups[1].id  # type: ignore[attr-defined]
    assert modelled_sub_group.name == new_data["name"]  # type: ignore[attr-defined]
    assert modelled_sub_group.description == mocked_sub_groups[1].description  # type: ignore[attr-defined]

    # Make a DELETE request to delete one sub-group
    response = await async_client.delete(
        f"/api/v1/group/{str(mocked_sub_groups[0].id)}",
    )
    assert response.status_code == 200

    # Make a GET request to get deleted sub-group by id fails
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_groups[0].id)}",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Group not found."}


# endregion: Sub Group tests


# region: Sub-sub Group tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_all_sub_sub_group_endpoints(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    access_to_one_parent,
    mocked_provide_http_token_payload,
    add_many_test_sub_sub_groups,
):
    """Tests the sub_sub_group endpoints of the API."""
    _ = app_override_provide_http_token_payload

    subgroup_id = await access_to_one_parent(Group)

    # Make a POST request to create the sub-sub-group
    response = await async_client.post(
        f"/api/v1/group/?parent-id={subgroup_id}&inherit=true",
        json=many_test_sub_sub_groups[0],
    )
    # Addition for stand-alone sub-sub-groups:
    # response = await async_client.post(
    #     "/api/v1/group/",
    #     json=many_test_sub_sub_groups[0],
    # )

    assert response.status_code == 201
    created_sub_sub_group = Group(**response.json())
    assert created_sub_sub_group.id is not None
    assert response.json()["category"] == "sub-sub-group"
    assert created_sub_sub_group.name == many_test_sub_sub_groups[0]["name"]  # type: ignore[attr-defined]
    assert (
        created_sub_sub_group.description == many_test_sub_sub_groups[0]["description"]  # type: ignore[attr-defined]
    )

    # add some more sub-sub groups:
    # note: the first one is going to be double with different id's
    mocked_sub_sub_groups = await add_many_test_sub_sub_groups(
        mocked_provide_http_token_payload
    )
    created_sub_sub_group.id = uuid.UUID(created_sub_sub_group.id)  # type: ignore[arg-type]
    expected_sub_sub_groups = [created_sub_sub_group] + mocked_sub_sub_groups
    expected_sub_sub_groups = sorted(expected_sub_sub_groups, key=lambda x: x.id)

    # Make a GET request to get all sub-sub-groups
    response = await async_client.get(
        "/api/v1/group/",
    )
    assert response.status_code == 200
    read_sub_sub_groups = response.json()
    assert len(read_sub_sub_groups) == len(expected_sub_sub_groups)
    for read_child, expected_child in zip(read_sub_sub_groups, expected_sub_sub_groups):
        modelled_sub_sub_group = GroupRead(**read_child)
        assert read_child["category"] == "sub-sub-group"
        assert modelled_sub_sub_group.id == expected_child.id  # type: ignore[attr-defined]
        assert modelled_sub_sub_group.name == expected_child.name  # type: ignore[attr-defined]
        assert modelled_sub_sub_group.description == expected_child.description  # type: ignore[attr-defined]

    snapshot_response = await async_client.get("/api/v1/group/snapshot")
    assert snapshot_response.status_code == 200
    assert snapshot_response.headers["X-Entity-Cursor"].isdigit()
    assert {item["id"] for item in snapshot_response.json()} == {
        str(group.id) for group in expected_sub_sub_groups
    }

    # Make a GET request to get one sub-sub-group by id
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_sub_groups[2].id)}",
    )
    assert response.status_code == 200
    read_sub_sub_group = response.json()
    modelled_sub_sub_group = GroupRead(**read_sub_sub_group)
    assert modelled_sub_sub_group.id == mocked_sub_sub_groups[2].id  # type: ignore[attr-defined]
    assert modelled_sub_sub_group.name == mocked_sub_sub_groups[2].name  # type: ignore[attr-defined]
    assert modelled_sub_sub_group.description == mocked_sub_sub_groups[2].description  # type: ignore[attr-defined]

    # Make a PUT request to update one sub-sub-group
    new_data = {"name": "The updated title of a child."}

    response = await async_client.put(
        f"/api/v1/group/{str(mocked_sub_sub_groups[1].id)}",
        json=new_data,
    )
    assert response.status_code == 200
    read_sub_sub_group = response.json()
    modelled_sub_sub_group = GroupRead(**read_sub_sub_group)
    assert modelled_sub_sub_group.id == mocked_sub_sub_groups[1].id  # type: ignore[attr-defined]
    assert modelled_sub_sub_group.name == new_data["name"]  # type: ignore[attr-defined]
    assert modelled_sub_sub_group.description == mocked_sub_sub_groups[1].description  # type: ignore[attr-defined]

    # Make a DELETE request to delete one sub-sub-group
    response = await async_client.delete(
        f"/api/v1/group/{str(mocked_sub_sub_groups[0].id)}",
    )
    assert response.status_code == 200

    # Make a GET request to get deleted sub-sub-group by id fails
    response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_sub_groups[0].id)}",
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Group not found."}


# endregion: Sub-sub_sub Group tests


# region: identity hierarchy tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write, token_user1_read_write],
    indirect=True,
)
async def test_user_access_through_inheritance_from_direct_group_membership(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
    mock_guards,
    add_many_test_protected_resources,
    add_one_test_access_policy,
    add_many_test_groups,
    current_user_from_azure_token,
):
    """Tests user access through inheritance from direct group membership."""
    _ = app_override_provide_http_token_payload

    current_user = current_test_user

    mocked_groups = await add_many_test_groups()

    # created_hierarchy = await post_existing_user_to_group(
    #     current_user.user_id,
    #     mocked_groups[1].id,
    #     inherit=True,
    #     token_payload=token_admin_read_write,
    #     guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    # )
    # assert created_hierarchy.parent_id == mocked_groups[1].id
    # assert created_hierarchy.child_id == current_user.user_id
    # assert created_hierarchy.inherit is True
    created_hierarchies = await post_relationship(
        parent_id=mocked_groups[1].id,
        child_id=current_user.user_id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_hierarchies.parent_id == mocked_groups[1].id
    assert created_hierarchies.child_id == current_user.user_id
    assert created_hierarchies.inherit is True

    mocked_protected_resources = await add_many_test_protected_resources()

    # Give read access to the group to the resource:
    policy = {
        "resource_id": str(mocked_protected_resources[2].id),
        "identity_id": str(mocked_groups[1].id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 200
    read_resource = ProtectedResourceRead(**response.json())
    assert read_resource.id == mocked_protected_resources[2].id  # type: ignore[attr-defined]
    assert read_resource.name == mocked_protected_resources[2].name  # type: ignore[attr-defined]
    assert read_resource.description == mocked_protected_resources[2].description  # type: ignore[attr-defined]

    current_admin_user = await current_user_from_azure_token(token_admin_read_write)
    async with AccessLoggingCRUD() as crud:
        access_log = await crud.read_resource_last_accessed_at(
            resource_id=mocked_protected_resources[2].id,
            current_user=current_admin_user,
        )

    assert access_log.resource_id == mocked_protected_resources[2].id
    assert access_log.identity_id == current_user.user_id
    assert access_log.action == "read"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write, token_user2_read_write],
    indirect=True,
)
async def test_user_access_prohibited_through_inheritance_missing_group_membership(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
    mock_guards,
    add_many_test_protected_resources,
    add_one_test_access_policy,
    add_many_test_groups,
    current_user_from_azure_token,
):
    """Tests user access through inheritance from direct group membership."""
    _ = app_override_provide_http_token_payload

    current_user = current_test_user

    mocked_groups = await add_many_test_groups()

    created_hierarchies = await post_relationship(
        parent_id=mocked_groups[1].id,
        child_id=current_user.user_id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_hierarchies.parent_id == mocked_groups[1].id
    assert created_hierarchies.child_id == current_user.user_id
    assert created_hierarchies.inherit is True

    mocked_protected_resources = await add_many_test_protected_resources()

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 404
    assert response.text == '{"detail":"ProtectedResource not found."}'


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write, token_user1_read_write],
    indirect=True,
)
async def test_user_access_through_inheritance_from_indirect_group_membership(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
    mock_guards,
    add_many_test_protected_resources,
    add_one_test_access_policy,
    add_many_test_ueber_groups,
    add_many_test_groups,
    add_many_test_sub_groups,
    current_user_from_azure_token,
):
    """Tests user access through inheritance from direct group membership."""
    _ = app_override_provide_http_token_payload

    current_user = current_test_user

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()
    mocked_sub_groups = await add_many_test_sub_groups()

    created_user_sub_group_membership = await post_relationship(
        parent_id=mocked_sub_groups[2].id,
        child_id=current_user.user_id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_user_sub_group_membership.parent_id == mocked_sub_groups[2].id
    assert created_user_sub_group_membership.child_id == current_user.user_id
    assert created_user_sub_group_membership.inherit is True

    created_sub_group_group_memberships = await post_relationship(
        parent_id=mocked_groups[1].id,
        child_id=mocked_sub_groups[2].id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_sub_group_group_memberships.parent_id == mocked_groups[1].id
    assert created_sub_group_group_memberships.child_id == mocked_sub_groups[2].id
    assert created_sub_group_group_memberships.inherit is True

    created_group_ueber_group_membership = await post_relationship(
        parent_id=mocked_ueber_groups[0].id,
        child_id=mocked_groups[1].id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_group_ueber_group_membership.parent_id == mocked_ueber_groups[0].id
    assert created_group_ueber_group_membership.child_id == mocked_groups[1].id
    assert created_group_ueber_group_membership.inherit is True

    mocked_protected_resources = await add_many_test_protected_resources()

    # Give read access to the group to the resource:
    policy = {
        "resource_id": str(mocked_protected_resources[2].id),
        "identity_id": str(mocked_ueber_groups[0].id),
        "action": "read",
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 200
    read_resource = ProtectedResourceRead(**response.json())
    assert read_resource.id == mocked_protected_resources[2].id  # type: ignore[attr-defined]
    assert read_resource.name == mocked_protected_resources[2].name  # type: ignore[attr-defined]
    assert read_resource.description == mocked_protected_resources[2].description  # type: ignore[attr-defined]

    current_admin_user = await current_user_from_azure_token(token_admin_read_write)
    async with AccessLoggingCRUD() as crud:
        access_log = await crud.read_resource_last_accessed_at(
            resource_id=mocked_protected_resources[2].id,
            current_user=current_admin_user,
        )

    assert access_log.resource_id == mocked_protected_resources[2].id
    assert access_log.identity_id == current_user.user_id
    assert access_log.action == "read"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_access_prohibited_from_indirect_group_membership_missing_inheritance(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
    mock_guards,
    add_many_test_protected_resources,
    add_one_test_access_policy,
    add_many_test_ueber_groups,
    add_many_test_groups,
    add_many_test_sub_groups,
    current_user_from_azure_token,
):
    """Tests user access through inheritance from direct group membership."""
    _ = app_override_provide_http_token_payload

    current_user = current_test_user

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()
    mocked_sub_groups = await add_many_test_sub_groups()

    created_user_sub_group_memberships = await post_relationship(
        parent_id=mocked_sub_groups[2].id,
        child_id=current_user.user_id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_user_sub_group_memberships.parent_id == mocked_sub_groups[2].id
    assert created_user_sub_group_memberships.child_id == current_user.user_id
    assert created_user_sub_group_memberships.inherit is True

    created_sub_group_group_memberships = await post_relationship(
        parent_id=mocked_groups[1].id,
        child_id=mocked_sub_groups[2].id,
        inherit=False,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_sub_group_group_memberships.parent_id == mocked_groups[1].id
    assert created_sub_group_group_memberships.child_id == mocked_sub_groups[2].id
    assert created_sub_group_group_memberships.inherit is False

    created_group_ueber_group_membership = await post_relationship(
        parent_id=mocked_ueber_groups[0].id,
        child_id=mocked_groups[1].id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_group_ueber_group_membership.parent_id == mocked_ueber_groups[0].id
    assert created_group_ueber_group_membership.child_id == mocked_groups[1].id
    assert created_group_ueber_group_membership.inherit is True

    mocked_protected_resources = await add_many_test_protected_resources()

    # Give read access to the group to the resource:
    policy = {
        "resource_id": str(mocked_protected_resources[2].id),
        "identity_id": str(mocked_ueber_groups[0].id),
        "action": "read",
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 404
    assert response.text == '{"detail":"ProtectedResource not found."}'


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_access_prohibited_after_deleting_group_with_direct_group_membership(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_test_user,
    mock_guards,
    add_many_test_protected_resources,
    add_one_test_access_policy,
    add_many_test_groups,
    current_user_from_azure_token,
):
    """Tests user access through inheritance from direct group membership."""
    _ = app_override_provide_http_token_payload

    current_user = current_test_user

    mocked_groups = await add_many_test_groups()

    created_hierarchy = await post_relationship(
        parent_id=mocked_groups[1].id,
        child_id=current_user.user_id,
        inherit=True,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )
    assert created_hierarchy.parent_id == mocked_groups[1].id
    assert created_hierarchy.child_id == current_user.user_id
    assert created_hierarchy.inherit is True

    mocked_protected_resources = await add_many_test_protected_resources()

    # Give read access to the group to the resource:
    policy = {
        "resource_id": str(mocked_protected_resources[2].id),
        "identity_id": str(mocked_groups[1].id),
        "action": "read",
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 200
    read_resource = ProtectedResourceRead(**response.json())
    assert read_resource.id == mocked_protected_resources[2].id  # type: ignore[attr-defined]
    assert read_resource.name == mocked_protected_resources[2].name  # type: ignore[attr-defined]
    assert read_resource.description == mocked_protected_resources[2].description  # type: ignore[attr-defined]

    current_admin_user = await current_user_from_azure_token(token_admin_read_write)
    async with AccessLoggingCRUD() as crud:
        access_log = await crud.read_resource_last_accessed_at(
            resource_id=mocked_protected_resources[2].id,
            current_user=current_admin_user,
        )

    assert access_log.resource_id == mocked_protected_resources[2].id
    assert access_log.identity_id == current_user.user_id
    assert access_log.action == "read"

    # Delete group:
    await delete_group(
        mocked_groups[1].id,
        token_payload=token_admin_read_write,
        guards=mock_guards(scopes=["api.write"], roles=["Admin"]),
    )

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[2].id)}"
    )
    assert response.status_code == 404
    assert response.text == '{"detail":"ProtectedResource not found."}'


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_deletes_parent_and_recursive_group_children_stay(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_test_group,
    add_one_test_sub_group,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    # setting up the database:
    parent_group = await add_one_test_group(many_test_groups[0])
    children_sub_groups = []
    for sub_group in many_test_sub_groups:
        added_sub_group = await add_one_test_sub_group(
            sub_group, parent_id=parent_group.id
        )
        children_sub_groups.append(added_sub_group)
    children_sub_groups = sorted(children_sub_groups, key=lambda x: x.id)

    # Check for existance of sub-groups in groups
    get_group_response = await async_client.get(
        f"/api/v1/group/{str(parent_group.id)}",
    )
    read_group = get_group_response.json()
    assert get_group_response.status_code == 200
    assert uuid.UUID(read_group["id"]) == parent_group.id
    assert read_group["name"] == parent_group.name
    assert read_group["description"] == parent_group.description
    for existing, read in zip(children_sub_groups, read_group["child_groups"]):
        assert existing.id == uuid.UUID(read["id"])
        assert existing.name == read["name"]
        assert existing.description == read["description"]

    # Make a DELETE request to delete group
    delete_response = await async_client.delete(
        f"/api/v1/group/{str(parent_group.id)}",
    )
    assert delete_response.status_code == 200

    # Group children support standalone existence even without another parent.
    for child in children_sub_groups:
        response = await async_client.get(
            f"/api/v1/group/{str(child.id)}",
        )
        assert response.status_code == 200, response.text
        assert response.json()["id"] == str(child.id)
        assert response.json()["category"] == "sub-group"
        assert response.json()["parent_groups"] == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_deletes_parent_and_standalone_child_stays(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_test_ueber_group,
    add_one_test_group,
    add_one_parent_child_identity_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    # setting up the database:
    parent_ueber_group = await add_one_test_ueber_group(many_test_ueber_groups[0])
    added_group = await add_one_test_group(many_test_groups[0])
    await add_one_parent_child_identity_relationship(
        child_id=added_group.id,
        parent_id=parent_ueber_group.id,
        child_type=IdentityType.group,
    )

    # Check for existance of group in ueber-group
    get_ueber_group_response = await async_client.get(
        f"/api/v1/group/{str(parent_ueber_group.id)}",
    )
    read_ueber_group = get_ueber_group_response.json()
    assert get_ueber_group_response.status_code == 200
    assert uuid.UUID(read_ueber_group["id"]) == parent_ueber_group.id
    assert read_ueber_group["name"] == parent_ueber_group.name
    assert read_ueber_group["description"] == parent_ueber_group.description
    assert read_ueber_group["child_groups"][0]["id"] == str(added_group.id)
    assert read_ueber_group["child_groups"][0]["name"] == added_group.name
    assert read_ueber_group["child_groups"][0]["description"] == added_group.description

    # Make a DELETE request to delete ueber-group
    delete_response = await async_client.delete(
        f"/api/v1/group/{str(parent_ueber_group.id)}",
    )
    assert delete_response.status_code == 200

    # Check that group stayed:
    response = await async_client.get(
        f"/api/v1/group/{str(added_group.id)}",
    )
    assert response.status_code == 200
    group_read = response.json()
    assert uuid.UUID(group_read["id"]) == added_group.id
    assert group_read["name"] == added_group.name
    assert group_read["description"] == added_group.description


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_deletes_parent_and_recursive_group_child_with_other_parent_stays(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_test_group,
    add_one_test_sub_group,
    add_one_parent_child_identity_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    # setting up the database:
    parent_group0 = await add_one_test_group(many_test_groups[0])
    parent_group1 = await add_one_test_group(many_test_groups[1])
    added_sub_group = await add_one_test_sub_group(
        many_test_sub_groups[0], parent_id=parent_group0.id
    )
    await add_one_parent_child_identity_relationship(
        child_id=added_sub_group.id, parent_id=parent_group1.id
    )

    # Check for existance of sub-group in groups
    get_group0_response = await async_client.get(
        f"/api/v1/group/{str(parent_group0.id)}",
    )
    read_group0 = get_group0_response.json()
    assert get_group0_response.status_code == 200
    assert uuid.UUID(read_group0["id"]) == parent_group0.id
    assert uuid.UUID(read_group0["child_groups"][0]["id"]) == added_sub_group.id

    get_group1_response = await async_client.get(
        f"/api/v1/group/{str(parent_group1.id)}",
    )
    read_group1 = get_group1_response.json()
    assert get_group1_response.status_code == 200
    assert uuid.UUID(read_group1["id"]) == parent_group1.id
    assert uuid.UUID(read_group1["child_groups"][0]["id"]) == added_sub_group.id

    # Make a DELETE request to delete group
    delete_response = await async_client.delete(
        f"/api/v1/group/{str(parent_group0.id)}",
    )
    assert delete_response.status_code == 200

    # Check that subgroup stayed:
    response = await async_client.get(
        f"/api/v1/group/{str(added_sub_group.id)}",
    )
    assert response.status_code == 200
    subgroup_read = response.json()
    assert uuid.UUID(subgroup_read["id"]) == added_sub_group.id
    assert subgroup_read["name"] == added_sub_group.name
    assert subgroup_read["description"] == added_sub_group.description

    # Check that other group still has sub-group as child:
    get_group1_response_after_delete = await async_client.get(
        f"/api/v1/group/{str(parent_group1.id)}",
    )
    read_group1_after_delete = get_group1_response_after_delete.json()
    assert get_group1_response_after_delete.status_code == 200
    assert uuid.UUID(read_group1_after_delete["id"]) == parent_group1.id
    assert (
        uuid.UUID(read_group1_after_delete["child_groups"][0]["id"])
        == added_sub_group.id
    )
    assert read_group1_after_delete["child_groups"][0]["name"] == added_sub_group.name
    assert (
        read_group1_after_delete["child_groups"][0]["description"]
        == added_sub_group.description
    )


# endregion identity hierarchy tests


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
@pytest.mark.parametrize(
    "field", ["azure_user_id", "azure_tenant_id", "linkedin_user_id"]
)
async def test_admin_can_assign_provider_identity_on_create_but_not_update(
    async_client, app_override_provide_http_token_payload, current_test_user, field
):
    identifier = str(uuid.uuid4())
    created = await async_client.post("/api/v1/user/", json={field: identifier})
    assert created.status_code == 201
    assert created.json()[field] == identifier

    before = await async_client.get(f"/api/v1/user/{current_test_user.user_id}")
    assert before.status_code == 200
    original_identifier = before.json()[field]
    updated = await async_client.put(
        f"/api/v1/user/{current_test_user.user_id}",
        json={field: identifier, "is_active": False},
    )
    assert updated.status_code == 200
    assert updated.json()[field] == original_identifier

    profile = await async_client.put(
        "/api/v1/user/me",
        json={"id": str(current_test_user.user_id), field: identifier},
    )
    assert profile.status_code == 422


@pytest.mark.anyio
async def test_linkedin_identity_self_signs_up_through_user_me(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    subject = f"linkedin-route-{uuid.uuid4()}"
    identity = VerifiedIdentity(IdentityProvider.linkedin, {"sub": subject})
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: identity

    created = await async_client.get("/api/v1/user/me")
    existing = await async_client.get("/api/v1/user/me")

    assert created.status_code == 201
    assert existing.status_code == 200
    created_user = created.json()
    assert created_user["linkedin_user_id"] == subject
    assert created_user["azure_user_id"] is None
    assert created_user["azure_tenant_id"] is None

    updated = await async_client.put(
        "/api/v1/user/me",
        json={
            "id": created_user["id"],
            "user_account": {"ai_enabled": True},
            "user_profile": {"contrast": 0.5},
        },
    )

    assert updated.status_code == 200
    assert updated.json()["user_account"]["ai_enabled"] is True
    assert updated.json()["user_profile"]["contrast"] == 0.5
    assert updated.json()["azure_token_roles"] == []
    assert updated.json()["azure_token_groups"] == []
