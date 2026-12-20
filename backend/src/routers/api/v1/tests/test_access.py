import uuid
from datetime import datetime, timedelta
from typing import List

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from core.types import Action, CurrentUserData, IdentityType, ResourceType
from crud.access import AccessPolicyCRUD
from models.access import (
    AccessLogCreate,
    AccessLogRead,
    AccessPolicy,
    AccessPolicyRead,
    IdentityHierarchy,
    IdentityHierarchyRead,
    ResourceHierarchy,
    ResourceHierarchyRead,
)
from models.demo_resource import DemoResource
from models.identity import AzureGroup, GroupRead, User
from models.protected_resource import (
    ProtectedChild,
    ProtectedResource,
    ProtectedResourceRead,
)
from tests.utils import (
    azure_group_id1,
    azure_group_id2,
    azure_group_id3,
    azure_group_id4,
    current_user_data_admin,
    identity_id_user1,
    identity_id_user2,
    identity_id_user3,
    many_test_azure_users,
    many_test_policies,
    resource_id1,
    resource_id2,
    resource_id3,
    resource_id4,
    resource_id5,
    resource_id7,
    resource_id9,
    token_admin,
    token_admin_read,
    token_admin_read_write,
    token_admin_write,
    token_user1_read,
    token_user1_read_write,
    token_user1_write,
    token_user2_read,
    token_user2_read_write,
    token_user2_write,
)

# region AccessPolicy tests:

# Note: There are also plenty of tests for the access CRUD!!

# Nomenclature:
# ✔︎ implemented
# X missing tests
# - not implemented

# implement protected routes for:
# AccessPolicies:
# ✔︎ create (share with identity, i.e. user, group)
# ✔︎ create (public share)
# ✔︎ make a generic for the above two - checks are handled in model AccessPolicyCreate!
# ✔︎ read all (check who has access)
# ✔︎ read by resource_id - use filter
# ✔︎ read by resource_type - use filter - join with IdentifierTypeTable
# ✔︎ read by identity - use filter
# ✔︎ read by identity_type - use filter - join with IdentifierTypeTable (can wait)
# ✔︎ change access Action (own, write, read) -> use delete first and then create; but update model can be used: derive from Create and add new action!
# ✔︎ delete (unshare)

# region: ## POST tests:
# more detailed tests are done on CRUD level in test_access_crud.py


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_posts_access_policies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_current_users,
    register_many_resources,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = register_many_current_users
    _ = register_many_resources

    for policy in many_test_policies:
        response = await async_client.post("/api/v1/access/policy", json=policy)

        assert response.status_code == 201
        content = response.json()
        assert int(content["id"])
        assert content["resource_id"] == policy["resource_id"]
        if "identity_id" in policy:
            assert content["identity_id"] == policy["identity_id"]
        assert content["action"] == policy["action"]
        if "public" in policy:
            assert content["public"] == policy["public"]
        else:
            assert content["public"] is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_posts_access_policies_for_non_existing_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_current_users,
    # register_many_resources,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = register_many_current_users

    for policy in many_test_policies:
        response = await async_client.post("/api/v1/access/policy", json=policy)

        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_posts_non_public_access_policies_for_non_existing_identities(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_resources,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = register_many_resources

    private_test_policies = many_test_policies[0:9].copy()

    for policy in private_test_policies:
        response = await async_client.post("/api/v1/access/policy", json=policy)

        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_posts_public_access_policies_for_non_existing_identities(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_resources,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = register_many_resources

    public_test_policy = many_test_policies[9].copy()

    response = await async_client.post("/api/v1/access/policy", json=public_test_policy)

    assert response.status_code == 201
    content = response.json()
    assert int(content["id"])
    assert content["resource_id"] == public_test_policy["resource_id"]
    assert content["identity_id"] is None
    assert content["action"] == public_test_policy["action"]
    assert content["public"] is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_with_owner_rights_posts_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
    register_one_identity,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    new_user_id = uuid.uuid4()
    await register_one_identity(new_user_id, User)

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "identity_id": str(new_user_id),
        "action": Action.read,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 201

    assert payload["id"] != policies_in_database[2].id

    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["identity_id"] == str(new_user_id)
    assert payload["action"] == new_share["action"]
    assert payload["public"] is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_with_owner_rights_posts_public_read_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "public": True,
        "action": Action.read,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 201

    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["action"] == new_share["action"]
    assert payload["public"] is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_with_owner_rights_posts_public_write_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "public": True,
        "action": Action.write,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 201

    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["action"] == new_share["action"]
    assert payload["public"] is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
# TBD: consider if this should be failing?
async def test_user_with_owner_rights_posts_public_own_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "public": True,
        "action": Action.own,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 201

    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["action"] == new_share["action"]
    assert payload["public"] is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
# TBD: should this pass - so an owner of a policy can publish the resource publicly?
async def test_user_with_write_rights_posts_public_access_policy_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user not enough rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        }
    )

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "public": True,
        "action": Action.read,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 403
    assert payload == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
# TBD: should this pass - so an owner of a policy can publish the resource publicly?
async def test_user_with_read_rights_posts_public_access_policy_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests POST access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user not enough rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        }
    )

    new_share = {
        "resource_id": many_test_policies[2]["resource_id"],
        "public": True,
        "action": Action.read,
    }

    response = await async_client.post("/api/v1/access/policy", json=new_share)
    payload = response.json()

    assert response.status_code == 403
    assert payload == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write, token_user2_read_write],
    indirect=True,
)
async def test_user_posts_access_policies_without_access(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    """Tests POST access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    for policy in many_test_policies:
        response = await async_client.post("/api/v1/access/policy", json=policy)
        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden."}


# more like a get test, but takes a list of resources
@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET multiple access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id_for_query = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    test_policy = {
        "resource_id": str(resource_id1),
        "identity_id": str(current_user.user_id),
        "action": Action.own,  # user needs to own a resource for being allowed to read all access_policies
    }
    test_policy = await add_one_test_access_policy(test_policy)

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": resource_id_for_query,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }

    # Access policies for queried resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user3,
        "action": Action.write,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id_for_query,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        own_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    existing_policies_in_db = []
    for policy in target_policies:
        created_policy = await add_one_test_access_policy(policy)
        existing_policies_in_db.append(created_policy)

    response = await async_client.post(
        "/api/v1/access/policy/resources",
        json=[str(resource_id_for_query), str(resource_id1)],
    )
    payload = response.json()

    assert response.status_code == 200

    target_policies.append(many_test_policies[0])
    target_policies.append(many_test_policies[5])
    target_policies.append(many_test_policies[9])
    target_policies.append(test_policy)

    assert len(payload) == len(target_policies)

    for policy, target in zip(payload, existing_policies_in_db):
        received_policy = AccessPolicy.model_validate(policy)
        target_policy = AccessPolicy.model_validate(target)
        assert received_policy.id == target_policy.id
        assert received_policy.resource_id == target_policy.resource_id
        assert received_policy.identity_id == target_policy.identity_id
        assert received_policy.action == target_policy.action
        assert received_policy.public == target_policy.public


# More detailed delete tests in access CRUD!

# endregion: ## POST tests

# region: ## GET tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write, token_admin_read],
    indirect=True,
)
async def test_admin_gets_access_policies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    response = await async_client.get("/api/v1/access/policies")

    assert response.status_code == 200
    content = response.json()
    assert len(content) == len(many_test_policies) + 1
    # +1  for the user policy created, when the user accesses endpoint - not any more?
    for content, policy in zip(content, policies_in_database):
        # TBD: add model verification of results and compare the verified model?
        assert content["id"] == policy.id
        assert content["resource_id"] == str(policy.resource_id)
        assert content["identity_id"] == (
            str(policy.identity_id) if policy.identity_id else None
        )
        assert content["action"] == policy.action
        assert content["public"] == policy.public


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user1_read_write,
        token_user2_read,
        token_user2_read_write,
    ],
    indirect=True,
)
async def test_users_get_all_access_policies_only_return_own_policies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_one_test_access_policy,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    extra_resource_id = str(uuid.uuid4())

    policy = {
        "resource_id": extra_resource_id,
        "identity_id": current_user.user_id,
        "action": Action.own,
        "public": False,
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get("/api/v1/access/policies")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 2

    # The user should only see the policies for the resources they own and one owner policy to itself
    assert uuid.UUID(payload[0]["resource_id"]) == current_user.user_id
    assert uuid.UUID(payload[0]["identity_id"]) == current_user.user_id
    assert payload[0]["action"] == Action.own
    assert payload[0]["public"] is False
    assert payload[1]["resource_id"] == extra_resource_id
    assert uuid.UUID(payload[1]["identity_id"]) == current_user.user_id
    assert payload[1]["action"] == Action.own
    assert payload[1]["public"] is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_admin_read_write,
        token_admin_read,
    ],
    indirect=True,
)
async def test_admin_get_access_policies_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    existing_policies = add_many_test_access_policies

    response = await async_client.get(
        f"/api/v1/access/policy/resource/{str(existing_policies[2].resource_id)}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 2

    for policy, existing_policy in zip(payload[:2], existing_policies[1:3]):
        modelled_policy = AccessPolicy.model_validate(policy)
        assert modelled_policy.resource_id == existing_policy.resource_id
        assert modelled_policy.identity_id == (
            existing_policy.identity_id if existing_policy.identity_id else None
        )
        assert modelled_policy.action == existing_policy.action
        assert modelled_policy.public == existing_policy.public


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_admin_read_write,
        token_admin_read,
    ],
    indirect=True,
)
async def test_admin_get_access_policies_with_string_resource_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies

    response = await async_client.get("/api/v1/access/policy/resource/wrong-format")
    payload = response.json()

    assert response.status_code == 422
    assert "Input should be a valid UUID" in payload["detail"][0]["msg"]
    assert payload["detail"][0]["type"] == "uuid_parsing"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_admin_read_write,
        token_admin_read,
    ],
    indirect=True,
)
async def test_admin_get_access_policies_with_integer_resource_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies

    response = await async_client.get("/api/v1/access/policy/resource/45392874598")
    payload = response.json()

    assert response.status_code == 422
    assert "Input should be a valid UUID" in payload["detail"][0]["msg"]
    assert payload["detail"][0]["type"] == "uuid_parsing"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id_for_query = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": resource_id_for_query,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }

    # Access policies for queried resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id_for_query,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        own_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    existing_policies_in_db = []
    for policy in target_policies:
        created_policy = await add_one_test_access_policy(policy)
        existing_policies_in_db.append(created_policy)

    response = await async_client.get(
        f"/api/v1/access/policy/resource/{resource_id_for_query}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == len(target_policies)

    for policy, target in zip(payload, existing_policies_in_db):
        received_policy = AccessPolicy.model_validate(policy)
        target_policy = AccessPolicy.model_validate(target)
        assert received_policy.id == target_policy.id
        assert received_policy.resource_id == target_policy.resource_id
        assert received_policy.identity_id == target_policy.identity_id
        assert received_policy.action == target_policy.action
        assert received_policy.public == target_policy.public


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resource_without_being_owner(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id_for_query = str(uuid.uuid4())

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is missing owner rights of resource:
    write_test_access_policy_for_current_user = {
        "resource_id": resource_id_for_query,
        "identity_id": current_user.user_id,
        "action": Action.write,
    }

    # Access policies for queried resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id_for_query,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id_for_query,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        write_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    existing_policies_in_db = []
    for policy in target_policies:
        created_policy = await add_one_test_access_policy(policy)
        existing_policies_in_db.append(created_policy)

    response = await async_client.get(
        f"/api/v1/access/policy/resource/{resource_id_for_query}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_admin,
        token_admin_write,
        token_user1_write,
        token_user2_write,
    ],
    indirect=True,
)
async def test_get_access_policies_for_resource_missing_read_scope(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET existing access policies for specific resource without read scope."""
    _ = app_override_provide_http_token_payload
    existing_policies = add_many_test_access_policies

    response = await async_client.get(
        f"/api/v1/access/policy/resource/{str(existing_policies[2].resource_id)}"
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resource_type(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_entities,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    register_one_resource,
    register_one_identity,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    entities = register_many_entities

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    for entity in entities:
        policy = {
            "resource_id": str(entity.id),
            "identity_id": str(current_user.user_id),
            "action": Action.own,  # user needs to own a resource for being allowed to read all access_policies
        }
        policy = await add_one_test_access_policy(policy)

    admin_only_resources = [
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": ProtectedResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
    ]

    for resource in admin_only_resources:
        await register_one_resource(resource["id"], resource["type"])

    await register_one_identity(uuid.UUID(identity_id_user2), User)

    admin_only_policies = [
        {
            "resource_id": str(admin_only_resources[0]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # access user but write only
        },
        {
            "resource_id": str(admin_only_resources[1]["id"]),
            "action": Action.read,
            "public": True,
        },
        {
            "resource_id": str(admin_only_resources[2]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # access user but read only
        },
        {
            "resource_id": str(admin_only_resources[3]["id"]),
            "identity_id": str(identity_id_user2),
            "action": Action.own,  # another user owns the target resource
        },
    ]

    for policy in admin_only_policies:
        await add_one_test_access_policy(policy)

    access_policy_crud = AccessPolicyCRUD()
    async with access_policy_crud as crud:
        admin_response = await crud.read_access_policies_by_resource_type(
            CurrentUserData(**current_user_data_admin), ResourceType.demo_resource
        )
        assert len(admin_response) == 6
        assert admin_response[0].resource_id == uuid.UUID(resource_id1)
        assert admin_response[1].resource_id == uuid.UUID(resource_id2)
        assert admin_response[2].resource_id == uuid.UUID(resource_id9)
        assert admin_response[3].resource_id == admin_only_resources[0]["id"]
        assert admin_response[4].resource_id == admin_only_resources[2]["id"]
        assert admin_response[5].resource_id == admin_only_resources[3]["id"]

    response = await async_client.get(
        "/api/v1/access/policy/resource/type/DemoResource"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 3

    expected_results = [str(resource_id1), str(resource_id2), str(resource_id9)]

    for read_policy in payload:
        assert read_policy["resource_id"] in expected_results
        policy["type"] = ResourceType.demo_resource  # type: ignore[possibly-undefined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resource_type_with_write_rights_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_entities,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    register_one_resource,
    register_one_identity,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    entities = register_many_entities

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    for entity in entities:
        policy = {
            "resource_id": str(entity.id),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # user needs to own a resource for being allowed to read all access_policies
        }
        policy = await add_one_test_access_policy(policy)

    admin_only_resources = [
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": ProtectedResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
    ]

    for resource in admin_only_resources:
        await register_one_resource(resource["id"], resource["type"])

    await register_one_identity(uuid.UUID(identity_id_user2), User)

    admin_only_policies = [
        {
            "resource_id": str(admin_only_resources[0]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # access user but write only
        },
        {
            "resource_id": str(admin_only_resources[1]["id"]),
            "action": Action.read,
            "public": True,
        },
        {
            "resource_id": str(admin_only_resources[2]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # access user but read only
        },
        {
            "resource_id": str(admin_only_resources[3]["id"]),
            "identity_id": str(identity_id_user2),
            "action": Action.own,  # another user owns the target resource
        },
    ]

    for policy in admin_only_policies:
        await add_one_test_access_policy(policy)

    access_policy_crud = AccessPolicyCRUD()
    async with access_policy_crud as crud:
        admin_response = await crud.read_access_policies_by_resource_type(
            CurrentUserData(**current_user_data_admin), ResourceType.demo_resource
        )
        assert len(admin_response) == 6
        assert admin_response[0].resource_id == uuid.UUID(resource_id1)
        assert admin_response[1].resource_id == uuid.UUID(resource_id2)
        assert admin_response[2].resource_id == uuid.UUID(resource_id9)
        assert admin_response[3].resource_id == admin_only_resources[0]["id"]
        assert admin_response[4].resource_id == admin_only_resources[2]["id"]
        assert admin_response[5].resource_id == admin_only_resources[3]["id"]

    response = await async_client.get(
        "/api/v1/access/policy/resource/type/DemoResource"
    )
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_resource_type_with_read_rights_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_entities,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    register_one_resource,
    register_one_identity,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    entities = register_many_entities

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    for entity in entities:
        policy = {
            "resource_id": str(entity.id),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # user needs to own a resource for being allowed to read all access_policies
        }
        policy = await add_one_test_access_policy(policy)

    admin_only_resources = [
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": ProtectedResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
        {
            "id": uuid.uuid4(),
            "type": DemoResource,
        },
    ]

    for resource in admin_only_resources:
        await register_one_resource(resource["id"], resource["type"])

    await register_one_identity(uuid.UUID(identity_id_user2), User)

    admin_only_policies = [
        {
            "resource_id": str(admin_only_resources[0]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # access user but write only
        },
        {
            "resource_id": str(admin_only_resources[1]["id"]),
            "action": Action.read,
            "public": True,
        },
        {
            "resource_id": str(admin_only_resources[2]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # access user but read only
        },
        {
            "resource_id": str(admin_only_resources[3]["id"]),
            "identity_id": str(identity_id_user2),
            "action": Action.own,  # another user owns the target resource
        },
    ]

    for policy in admin_only_policies:
        await add_one_test_access_policy(policy)

    access_policy_crud = AccessPolicyCRUD()
    async with access_policy_crud as crud:
        admin_response = await crud.read_access_policies_by_resource_type(
            CurrentUserData(**current_user_data_admin), ResourceType.demo_resource
        )
        assert len(admin_response) == 6
        assert admin_response[0].resource_id == uuid.UUID(resource_id1)
        assert admin_response[1].resource_id == uuid.UUID(resource_id2)
        assert admin_response[2].resource_id == uuid.UUID(resource_id9)
        assert admin_response[3].resource_id == admin_only_resources[0]["id"]
        assert admin_response[4].resource_id == admin_only_resources[2]["id"]
        assert admin_response[5].resource_id == admin_only_resources[3]["id"]

    response = await async_client.get(
        "/api/v1/access/policy/resource/type/DemoResource"
    )
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read],
    indirect=True,
)
async def test_user_get_access_policies_for_non_existing_resource_type(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    response = await async_client.get("/api/v1/access/policy/resource/type/blablabla")
    payload = response.json()

    assert response.status_code == 422
    assert "Input should be" in payload["detail"][0]["msg"]
    assert payload["detail"][0]["type"] == "enum"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_identity(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id = str(uuid.uuid4())
    resource_id_other = str(uuid.uuid4())
    resource_id_third = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": resource_id,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }
    other_test_access_policy_for_current_user = {
        "resource_id": resource_id_other,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }
    third_test_access_policy_for_current_user = {
        "resource_id": resource_id_third,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }

    # # Access policies for resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        own_test_access_policy_for_current_user,
        other_test_access_policy_for_current_user,
        third_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/access/policy/identity/{str(current_user.user_id)}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 4
    # the 3 from above and one for the user itself, that gets registered when the user logs in

    users_own_policy = {
        "resource_id": str(current_user.user_id),
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }

    expected_results = [
        own_test_access_policy_for_current_user,
        other_test_access_policy_for_current_user,
        third_test_access_policy_for_current_user,
        users_own_policy,
    ]

    for read_policy in payload:
        assert read_policy["resource_id"] in [
            result["resource_id"] for result in expected_results
        ]
        assert read_policy["identity_id"] == str(current_user.user_id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_admin_read,
    ],
    indirect=True,
)
async def test_admin_get_access_policies_for_identity(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies

    resource_id = str(uuid.uuid4())
    resource_id_other = str(uuid.uuid4())
    resource_id_third = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": resource_id,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }
    write_test_access_policy_for_current_user = {
        "resource_id": resource_id_other,
        "identity_id": current_user.user_id,
        "action": Action.write,
    }
    read_test_access_policy_for_current_user = {
        "resource_id": resource_id_third,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }

    # # Access policies for resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        own_test_access_policy_for_current_user,
        write_test_access_policy_for_current_user,
        read_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    existing_policies_in_db = []
    for policy in target_policies:
        created_policy = await add_one_test_access_policy(policy)
        existing_policies_in_db.append(created_policy)

    response = await async_client.get(
        f"/api/v1/access/policy/identity/{str(current_user.user_id)}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 4
    # the 3 from above and one for the user itself, that gets registered when the user logs in

    users_own_policy = {
        "resource_id": str(current_user.user_id),
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }

    expected_results = [
        own_test_access_policy_for_current_user,
        write_test_access_policy_for_current_user,
        read_test_access_policy_for_current_user,
        users_own_policy,
    ]

    for read_policy in payload:
        assert read_policy["resource_id"] in [
            result["resource_id"] for result in expected_results
        ]
        assert read_policy["identity_id"] == str(current_user.user_id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_another_users_identity_being_owner_of_common_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id = str(uuid.uuid4())
    resource_id_other = str(uuid.uuid4())
    resource_id_third = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": resource_id,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }
    other_test_access_policy_for_current_user = {
        "resource_id": resource_id_other,
        "identity_id": current_user.user_id,
        "action": Action.own,
    }
    third_test_access_policy_for_current_user = {
        "resource_id": resource_id_third,
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }

    # # Access policies for resource for other users:
    own_test_access_policy_for_queried_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    third_test_access_policy_for_queried_user = {
        "resource_id": resource_id_third,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        own_test_access_policy_for_current_user,
        other_test_access_policy_for_current_user,
        third_test_access_policy_for_current_user,
        own_test_access_policy_for_queried_user,
        third_test_access_policy_for_queried_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/access/policy/identity/{str(identity_id_user2)}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 2

    expected_results = [
        own_test_access_policy_for_queried_user,
        third_test_access_policy_for_queried_user,
    ]

    for read_policy in payload:
        assert read_policy["resource_id"] in [
            result["resource_id"] for result in expected_results
        ]
        assert read_policy["identity_id"] == str(identity_id_user2)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
        token_user2_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_another_users_identity_without_owner_of_common_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    resource_id = str(uuid.uuid4())
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is not owner of resource:
    write_test_access_policy_for_current_user = {
        "resource_id": resource_id,
        "identity_id": current_user.user_id,
        "action": Action.write,
    }

    # # Access policies for resource for other users:
    own_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user2,
        "action": Action.own,
    }
    read2_test_access_policy_for_random_user = {
        "resource_id": resource_id,
        "identity_id": identity_id_user3,
        "action": Action.read,
    }
    read_public_test_access_policy = {
        "resource_id": resource_id,
        "action": Action.read,
        "public": True,
    }

    target_policies = [
        write_test_access_policy_for_current_user,
        own_test_access_policy_for_random_user,
        read2_test_access_policy_for_random_user,
        read_public_test_access_policy,
    ]

    existing_policies_in_db = []
    for policy in target_policies:
        created_policy = await add_one_test_access_policy(policy)
        existing_policies_in_db.append(created_policy)

    response = await async_client.get(
        f"/api/v1/access/policy/identity/{str(identity_id_user2)}"
    )
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_identity_type(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_entities,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    register_one_resource,
    register_one_identity,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    entities = register_many_entities

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    for entity in entities:
        policy = {
            "resource_id": str(entity.id),
            "identity_id": str(current_user.user_id),
            "action": Action.own,  # user needs to own a resource for being allowed to read all access_policies
        }
        policy = await add_one_test_access_policy(policy)

    admin_only_resources = [
        {
            "id": uuid.uuid4(),
            "type": AzureGroup,
        },
        {
            "id": uuid.uuid4(),
            "type": User,
        },
        {
            "id": uuid.uuid4(),
            "type": AzureGroup,
        },
        {
            "id": uuid.uuid4(),
            "type": User,
        },
    ]

    for resource in admin_only_resources:
        await register_one_resource(resource["id"], resource["type"])

    await register_one_identity(uuid.UUID(identity_id_user2), User)

    admin_only_policies = [
        {
            "resource_id": str(admin_only_resources[0]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # access user but write only
        },
        {
            "resource_id": str(admin_only_resources[1]["id"]),
            "action": Action.read,
            "public": True,
        },
        {
            "resource_id": str(admin_only_resources[2]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # access user but read only
        },
        {
            "resource_id": str(admin_only_resources[3]["id"]),
            "identity_id": str(identity_id_user2),
            "action": Action.own,  # another user owns the target resource
        },
    ]

    for policy in admin_only_policies:
        await add_one_test_access_policy(policy)

    access_policy_crud = AccessPolicyCRUD()
    async with access_policy_crud as crud:
        admin_response = await crud.read_access_policies_by_identity_type(
            CurrentUserData(**current_user_data_admin), IdentityType.azure_group
        )
        assert len(admin_response) == 6
        assert admin_response[0].resource_id == uuid.UUID(azure_group_id1)
        assert admin_response[1].resource_id == uuid.UUID(azure_group_id2)
        assert admin_response[2].resource_id == uuid.UUID(azure_group_id3)
        assert admin_response[3].resource_id == uuid.UUID(azure_group_id4)
        assert admin_response[4].resource_id == admin_only_resources[0]["id"]
        assert admin_response[5].resource_id == admin_only_resources[2]["id"]

    response = await async_client.get("/api/v1/access/policy/identity/type/AzureGroup")
    payload = response.json()

    assert response.status_code == 200

    assert len(payload) == 4

    expected_results = [
        str(azure_group_id1),
        str(azure_group_id2),
        str(azure_group_id3),
        str(azure_group_id4),
    ]

    for read_policy in payload:
        assert read_policy["resource_id"] in expected_results
        policy["type"] = ResourceType.demo_resource  # type: ignore[possibly-undefined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read,
    ],
    indirect=True,
)
async def test_user_get_access_policies_for_identity_type_missing_owner_rights(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_entities,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    register_one_resource,
    register_one_identity,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    entities = register_many_entities

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    for entity in entities:
        policy = {
            "resource_id": str(entity.id),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # user needs to own a resource for being allowed to read all access_policies
        }
        policy = await add_one_test_access_policy(policy)

    admin_only_resources = [
        {
            "id": uuid.uuid4(),
            "type": AzureGroup,
        },
        {
            "id": uuid.uuid4(),
            "type": User,
        },
        {
            "id": uuid.uuid4(),
            "type": AzureGroup,
        },
        {
            "id": uuid.uuid4(),
            "type": User,
        },
    ]

    for resource in admin_only_resources:
        await register_one_resource(resource["id"], resource["type"])

    await register_one_identity(uuid.UUID(identity_id_user2), User)

    admin_only_policies = [
        {
            "resource_id": str(admin_only_resources[0]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.write,  # access user but write only
        },
        {
            "resource_id": str(admin_only_resources[1]["id"]),
            "action": Action.read,
            "public": True,
        },
        {
            "resource_id": str(admin_only_resources[2]["id"]),
            "identity_id": str(current_user.user_id),
            "action": Action.read,  # access user but read only
        },
        {
            "resource_id": str(admin_only_resources[3]["id"]),
            "identity_id": str(identity_id_user2),
            "action": Action.own,  # another user owns the target resource
        },
    ]

    for policy in admin_only_policies:
        await add_one_test_access_policy(policy)

    access_policy_crud = AccessPolicyCRUD()
    async with access_policy_crud as crud:
        admin_response = await crud.read_access_policies_by_identity_type(
            CurrentUserData(**current_user_data_admin), IdentityType.azure_group
        )
        assert len(admin_response) == 6
        assert admin_response[0].resource_id == uuid.UUID(azure_group_id1)
        assert admin_response[1].resource_id == uuid.UUID(azure_group_id2)
        assert admin_response[2].resource_id == uuid.UUID(azure_group_id3)
        assert admin_response[3].resource_id == uuid.UUID(azure_group_id4)
        assert admin_response[4].resource_id == admin_only_resources[0]["id"]
        assert admin_response[5].resource_id == admin_only_resources[2]["id"]

    response = await async_client.get("/api/v1/access/policy/identity/type/AzureGroup")
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read],
    indirect=True,
)
async def test_user_get_access_policies_for_non_existing_identity_type(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    response = await async_client.get("/api/v1/access/policy/identity/type/blablabla")
    payload = response.json()

    assert response.status_code == 422
    assert "Input should be" in payload["detail"][0]["msg"]
    assert payload["detail"][0]["type"] == "enum"


# endregion: ## GET tests

# region: ## PUT tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_puts_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    update_policy = {
        **many_test_policies[2],
        "new_action": Action.own,
    }

    response = await async_client.put("/api/v1/access/policy", json=update_policy)
    payload = response.json()

    assert response.status_code == 200

    assert payload["id"] == policies_in_database[2].id
    assert payload["resource_id"] == update_policy["resource_id"]
    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["identity_id"] == update_policy["identity_id"]
    assert payload["identity_id"] == many_test_policies[2]["identity_id"]
    assert payload["action"] == update_policy["new_action"]
    assert payload["action"] != many_test_policies[2]["action"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_with_owner_rights_puts_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    update_policy = {
        **many_test_policies[2],
        "new_action": Action.own,
    }

    response = await async_client.put("/api/v1/access/policy", json=update_policy)
    payload = response.json()

    assert response.status_code == 200

    assert payload["id"] == policies_in_database[2].id
    assert payload["resource_id"] == update_policy["resource_id"]
    assert payload["resource_id"] == many_test_policies[2]["resource_id"]
    assert payload["identity_id"] == update_policy["identity_id"]
    assert payload["identity_id"] == many_test_policies[2]["identity_id"]
    assert payload["action"] == update_policy["new_action"]
    assert payload["action"] != many_test_policies[2]["action"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_with_owner_rights_puts_wrong_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[2]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    update_policy = {
        **many_test_policies[2],
        "action": Action.own,  # should be "new_action" instead of "action"
    }

    response = await async_client.put("/api/v1/access/policy", json=update_policy)
    payload = response.json()

    assert response.status_code == 422
    assert "Field required" in payload["detail"][0]["msg"]
    assert "missing" in payload["detail"][0]["type"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_without_owner_rights_puts_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_policies

    update_policy = {
        **many_test_policies[2],
        "new_action": Action.own,
    }

    response = await async_client.put("/api/v1/access/policy", json=update_policy)
    payload = response.json()

    assert response.status_code == 404

    assert payload == {"detail": "Access policy not found."}


# endregion: ## PUT tests

# region: ## DELETE tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_deletes_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    assert len(policies_in_database) == 10

    # should delete policies 0
    response = await async_client.delete(
        f"/api/v1/access/policy?resource-id={resource_id1}&identity-id={identity_id_user2}"
    )

    assert response.status_code == 200

    read_response = await async_client.get("/api/v1/access/policies")
    read_payload = read_response.json()

    assert len(read_payload) == 10
    # 1 deleted, but 1 created, when accessing the endpoint

    assert AccessPolicyRead(**read_payload[0]) == AccessPolicyRead(
        **policies_in_database[1].model_dump()
    )
    assert AccessPolicyRead(**read_payload[1]) == AccessPolicyRead(
        **policies_in_database[2].model_dump()
    )
    assert AccessPolicyRead(**read_payload[2]) == AccessPolicyRead(
        **policies_in_database[3].model_dump()
    )
    assert AccessPolicyRead(**read_payload[3]) == AccessPolicyRead(
        **policies_in_database[4].model_dump()
    )
    assert AccessPolicyRead(**read_payload[4]) == AccessPolicyRead(
        **policies_in_database[5].model_dump()
    )
    assert AccessPolicyRead(**read_payload[5]) == AccessPolicyRead(
        **policies_in_database[6].model_dump()
    )
    assert AccessPolicyRead(**read_payload[6]) == AccessPolicyRead(
        **policies_in_database[7].model_dump()
    )
    assert AccessPolicyRead(**read_payload[7]) == AccessPolicyRead(
        **policies_in_database[8].model_dump()
    )
    assert AccessPolicyRead(**read_payload[8]) == AccessPolicyRead(
        **policies_in_database[9].model_dump()
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_tries_to_delete_public_access_policy_without_resource_id(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    assert len(policies_in_database) == 10

    try:
        await async_client.delete("/api/v1/access/policy?public=True")
    except Exception as err:
        assert "Value error, Only one public resource can be deleted at a time." in str(
            err
        )
    else:
        pytest.fail("No Value error raised!")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_tries_to_delete_all_access_policy_with_owner_rights(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
):
    """Tests GET access policies, i.e. share."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    assert len(policies_in_database) == 10

    try:
        await async_client.delete("/api/v1/access/policy?Action=own")
    except Exception as err:
        assert (
            "Either resource_id or identity_id required when deleting policies."
            in str(err)
        )
    else:
        pytest.fail("No Value error raised!")


# # TBD: debug why this test fails!
@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_deletes_access_policy(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests DELETE access policy, i.e. stop sharing."""
    _ = app_override_provide_http_token_payload

    policies_in_database = add_many_test_access_policies

    assert len(policies_in_database) == 10

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Give current user owner rights for the tested resource
    permission_for_test = await add_one_test_access_policy(
        {
            "resource_id": many_test_policies[1]["resource_id"],
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
    )

    # should delete policy 3
    response = await async_client.delete(
        f"/api/v1/access/policy?resource-id={resource_id2}&identity-id={identity_id_user3}"
    )

    assert response.status_code == 200

    read_response = await async_client.get(
        f"/api/v1/access/policy/resource/{resource_id2}"
    )
    read_payload = read_response.json()

    assert len(read_payload) == 2
    # user has only access to 3 and deleted 1

    assert AccessPolicyRead(**read_payload[0]) == AccessPolicyRead(
        **policies_in_database[1].model_dump()
    )
    assert AccessPolicyRead(**read_payload[1]) == AccessPolicyRead(
        **permission_for_test.model_dump()
    )


# More detailed delete tests in access CRUD!

# endregion: ## DELETE tests

# endregion: AccessPolicy tests


# region Entity Type tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_get_entity_types(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_resources,
):
    """Tests GET entity types."""

    _ = app_override_provide_http_token_payload

    protected_resources = register_many_resources

    response = await async_client.get(f"/api/v1/access/type/{protected_resources[0]}")
    payload = response.json()

    assert response.status_code == 200

    assert payload == ResourceType.protected_resource


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_user_get_entity_types(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_resources,
):
    """Tests GET entity types."""

    _ = app_override_provide_http_token_payload

    protected_resources = register_many_resources

    response = await async_client.get(f"/api/v1/access/type/{protected_resources[0]}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Entity not found."


# endregion: Entity Type tests


# region AccessPermission tests

# Nomenclature:
# ✔︎ implemented
# X missing tests
# - not implemented

# AccessPermissions:
# ✔︎ user gets access permission for one resource with own permissions
# ✔︎ user gets access permission for one resource with own and write permissions
# ✔︎ user gets access permission for one resource with own, write and read permissions
# ✔︎ user gets access permission for one resource with write permissions
# ✔︎ user gets access permission for one resource with write and read permissions
# ✔︎ user gets access permission for one resource with read permissions
# ✔︎ user gets access permission for one resource without permissions
# ✔︎ user gets access permission for multiple resources


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_get_access_permission_for_resource_with_owner_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    own_test_access_policy_for_current_user = {
        "resource_id": str(resource_id1),
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }
    # write_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.write,
    # }
    # read_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.read,
    # }

    target_policies = [
        own_test_access_policy_for_current_user,
        # write_test_access_policy_for_current_user,
        # read_test_access_policy_for_current_user,
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.get(f"/api/v1/access/right/resource/{resource_id1}")
    assert response.status_code == 200
    permission = response.json()

    assert permission == Action.own


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_tries_to_add_write_policy_where_an_owner_policy_exists_already(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    write_test_access_policy_for_current_user = {
        "resource_id": str(resource_id1),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }

    await add_one_test_access_policy(write_test_access_policy_for_current_user)

    response = await async_client.get(f"/api/v1/access/right/resource/{resource_id1}")
    assert response.status_code == 200
    permission = response.json()

    assert permission == Action.write

    try:
        own_test_access_policy_for_current_user = {
            "resource_id": str(resource_id1),
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        }
        await add_one_test_access_policy(own_test_access_policy_for_current_user)
    except Exception as err:
        assert "409" in str(err)
        assert (
            "Access policy for identity and resource already exists. Update instead of create."
            in str(err)
        )
    else:
        pytest.fail("No exception raised!")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_get_access_permission_for_resource_with_write_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    # own_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.own,
    # }
    write_test_access_policy_for_current_user = {
        "resource_id": str(resource_id1),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    # read_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.read,
    # }

    target_policies = [
        # own_test_access_policy_for_current_user,
        write_test_access_policy_for_current_user,
        # read_test_access_policy_for_current_user,
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.get(f"/api/v1/access/right/resource/{resource_id1}")
    assert response.status_code == 200
    permission = response.json()

    assert permission == Action.write


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_get_access_permission_for_resource_with_read_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    # add_many_test_access_policies, # gives public rad access to all resources, so not good for this test!
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    # own_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.own,
    # }
    # write_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.write,
    # }
    read_test_access_policy_for_current_user = {
        "resource_id": str(resource_id1),
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }

    target_policies = [
        # own_test_access_policy_for_current_user,
        # write_test_access_policy_for_current_user,
        read_test_access_policy_for_current_user,
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.get(f"/api/v1/access/right/resource/{resource_id1}")
    assert response.status_code == 200
    permission = response.json()

    assert permission == Action.read


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_get_access_permission_for_resource_without_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    # add_many_test_access_policies, # gives public rad access to all resources, so not good for this test!
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload

    # current_user = await current_user_from_azure_token(
    #     mocked_provide_http_token_payload
    # )

    # Access policies for the querying user - which is owner of resource:
    # own_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.own,
    # }
    # write_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.write,
    # }
    # read_test_access_policy_for_current_user = {
    #     "resource_id": str(resource_id1),
    #     "identity_id": str(current_user.user_id),
    #     "action": Action.read,
    # }

    # target_policies = [
    #     # own_test_access_policy_for_current_user,
    #     # write_test_access_policy_for_current_user,
    #     read_test_access_policy_for_current_user,
    # ]

    # for policy in target_policies:
    #     await add_one_test_access_policy(policy)

    # TBD: why would this fail with resource_id1 in connection to add_many_test_access_policies?
    response = await async_client.get(f"/api/v1/access/right/resource/{resource_id1}")
    assert response.status_code == 200
    permission = response.json()

    assert permission is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_user_get_access_permission_for_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    register_many_resources,
    add_many_test_access_policies,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access policies, i.e. share."""

    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not used - but added so there's more stuff in the database

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    # Access policies for the querying user - which is owner of resource:
    target_policies = [
        {
            "resource_id": str(resource_id1),
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        },
        {
            "resource_id": str(resource_id4),
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        },
        {
            "resource_id": str(resource_id2),
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": str(resource_id5),
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": str(resource_id7),
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]

    for policy in target_policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/right/resources",
        json=[resource_id1, resource_id2, resource_id4, resource_id7, resource_id9],
    )
    assert response.status_code == 200
    result = response.json()

    assert len(result) == 5

    assert result[0] == Action.write
    assert result[1] == Action.own
    assert result[2] == Action.write
    assert result[3] == Action.own
    assert result[4] is None


# endregion AccessPermission tests

# region: AccessLog tests

# Note the write log tests are in test_access_crud, as access logs only get written from inside the app.

# Nomenclature:
# ✔︎ implemented
# X missing tests
# - not implemented

# AccessLogs:
# only read operations for log - no create, update, delete!
# implement as query parameters, wherever it makes sense?
# ✔︎ Admin reads all logs (admin only)
# ✔︎ Admin reads all logs for non-existing status_code
# ✔︎ User reads all logs fails
# ✔︎ Admin reads all logs with existing status_code
# ✔︎ Admin / User reads logs by resource_id
# ✔︎ Admin reads logs by resource_id for a specific identity_id
# ✔︎ User reads logs by resource_id without permission from access policies
# ✔︎ User reads logs by resource_id with write permission from access policies only fails
# ✔︎ User reads logs by resource_id with read permission from access policies only fails
# ✔︎ Admin reads logs by identity_id
# ✔︎ User reads access by identity for own identity
# ✔︎ User reads access by identity for other identity fails (consider if access policies can change that?)
# ✔︎ Admin / Users read resources first "own" log (created_at): corresponds to create
# ✔︎ Users read resources first "own" log (created_at) with write permission from access policies - date only, so everyone is allowed
# ✔︎ Users read resources first "own" log (created_at) with read permission from access policies - date only, so everyone is allowed
# ✔︎ Admin / Users read multiple resources first "own" log (created_at)
# ✔︎ Users read multiple resources first "own" log (created_at) - with write permissions only
# ✔︎ Users read multiple resources first "own" log (created_at) - with read permissions only
# ✔︎ Users read multiple resources first "own" log (created_at) - without permissions fails
# ✔︎ Admin / Users read resources latest access log (last_accessed)
# ✔︎ Users read resources latest access log (last_accessed) with write permission from access policies only fails - full access log - needs owner
# ✔︎ Users read resources latest access log (last_accessed) with read permission from access policies only fails - full access log - needs owner
# ✔︎ Admin / Users read multiple resources latest access log (last_accessed)
# ✔︎ Users read multiple resources latest access log (last_accessed) - with write permissions only - date-only, so everyone is allowed
# ✔︎ Users read multiple resources latest access log (last_accessed) - with read permissions only - date-only, so everyone is allowed
# ✔︎ Users read multiple resources latest access log (last_accessed) - without permissions fails
# ✔︎ Admin / User read access count - use func.count/len

# region: ## GET tests:


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_created_access_all_logs(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    database_logs = add_many_test_access_logs

    response = await async_client.get("/api/v1/access/logs")
    payload = response.json()

    assert response.status_code == 200

    for returned, expected in zip(payload, database_logs):
        returned = AccessLogRead(**returned)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code
        assert returned.time == expected.time


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_access_all_logs_with_non_existing_status_code_in_database(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    # No logs in the database
    # other than the ones created when the user logs in
    # But those have status_code 201!
    response = await async_client.get("/api/v1/access/logs?status-code=200")
    payload = response.json()

    assert response.status_code == 200

    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user1_read_write, token_user2_read],
    indirect=True,
)
async def test_user_gets_access_all_logs(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    access_logs = add_many_test_access_logs

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policy = {
        "resource_id": resource_id3,
        "identity_id": current_user.user_id,
        "action": Action.own,
        "public": False,
    }
    await add_one_test_access_policy(policy)

    # No logs in the database
    # other than the ones created when the user logs in
    # But those have status_code 201!
    response = await async_client.get("/api/v1/access/logs")
    payload = response.json()

    expected_logs = [
        access_logs[4],
        access_logs[5],
        access_logs[8],
        access_logs[11],
        access_logs[14],
        access_logs[15],
    ]

    assert response.status_code == 200

    for returned, expected in zip(payload, expected_logs):
        returned = AccessLogRead(**returned)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_gets_all_logs_with_status_code(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    # getting the one, that's created due to admin accessing the endpoint
    before_time = datetime.now()
    response = await async_client.get("/api/v1/access/logs?status-code=201")
    after_time = datetime.now()
    payload = response.json()

    assert response.status_code == 200

    current_admin_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    modelled_access_log = AccessLogRead(**payload[0])

    assert modelled_access_log.resource_id == current_admin_user.user_id
    assert modelled_access_log.identity_id == current_admin_user.user_id
    assert modelled_access_log.action == Action.own
    assert modelled_access_log.status_code == 201
    assert modelled_access_log.time >= before_time - timedelta(seconds=1)
    assert modelled_access_log.time <= after_time + timedelta(seconds=1)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read],
    indirect=True,
)
async def test_get_logs_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not relevant - just filling some data in the table

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id2,
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }
    await add_one_test_access_policy(policy)

    database_logs = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}")
    payload = response.json()

    assert response.status_code == 200
    assert len(payload) == 6

    expected_logs = [
        database_logs[1],
        database_logs[3],
        database_logs[6],
        database_logs[7],
        database_logs[10],
        database_logs[13],
    ]

    for returned, expected in zip(payload, expected_logs):
        returned = AccessLogRead(**returned)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code
        # TBD: there should be a couple of hours offset
        # probably wrong, because AccessLogCreate is used to place the test logs
        # and AccessLogCreate ignores the time attribute
        assert returned.time == expected.time


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_get_logs_for_resource_and_identity(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not relevant - just filling some data in the table

    database_logs = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id2}?identity-id={str(identity_id_user1)}"
    )
    payload = response.json()

    assert response.status_code == 200
    assert len(payload) == 3

    expected_logs = [
        database_logs[1],
        database_logs[10],
        database_logs[13],
    ]

    for returned, expected in zip(payload, expected_logs):
        returned = AccessLogRead(**returned)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code
        # TBD: debug time offset
        assert returned.time == expected.time


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user2_read],
    indirect=True,
)
async def test_get_logs_for_resource_without_permissions_from_policies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not relevant - just filling some data in the table

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}")
    payload = response.json()

    assert response.status_code == 200
    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_get_logs_for_resource_with_write_permission_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not relevant - just filling some data in the table

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id2,
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}")
    payload = response.json()

    assert response.status_code == 200
    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_get_logs_for_resource_with_read_permission_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_policies,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload
    _ = add_many_test_access_policies  # not relevant - just filling some data in the table

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id2,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}")
    payload = response.json()

    assert response.status_code == 200
    assert payload == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_admin_get_logs_for_identity(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    database_logs = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/identity/{str(identity_id_user3)}"
    )
    payload = response.json()

    assert response.status_code == 200
    assert len(payload) == 8

    expected_logs = [
        database_logs[3],
        database_logs[4],
        database_logs[5],
        database_logs[6],
        database_logs[7],
        database_logs[11],
        database_logs[14],
        database_logs[15],
    ]

    for returned, expected in zip(payload, expected_logs):
        returned = AccessLogRead(**returned)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code
        assert returned.time == expected.time


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_user_get_logs_for_identity(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_test_access_policy,
    add_one_test_access_log,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": "own",
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": "own",
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    access_logs = [
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "own",
            "status_code": 201,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "own",
            "status_code": 201,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id1,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "write",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id1,
            "action": "read",
            "status_code": 200,
        },
    ]

    for log in access_logs:
        await add_one_test_access_log(log)

    async with AccessPolicyCRUD() as access_policy_crud:
        policies = await access_policy_crud.read_access_policies_for_identity(
            CurrentUserData(**current_user_data_admin), current_user.user_id
        )

    before_time = datetime.now()
    response = await async_client.get(
        f"/api/v1/access/log/identity/{str(current_user.user_id)}"
    )
    after_time = datetime.now()
    payload = response.json()

    assert response.status_code == 200
    assert len(payload) == 9

    # Note: the first two logs are created through user self-sign up and user reading itself
    for returned, expected in zip(payload[1:], access_logs):
        returned = AccessLogRead(**returned)
        expected = AccessLogCreate(**expected)
        assert int(returned.id)
        assert returned.resource_id == expected.resource_id
        assert returned.identity_id == expected.identity_id
        assert returned.action == expected.action
        assert returned.status_code == expected.status_code
        assert returned.time > before_time - timedelta(seconds=1)
        assert returned.time < after_time + timedelta(seconds=1)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read],
    indirect=True,
)
async def test_user_get_logs_for_identity_with_write_and_read_permission_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_test_access_policy,
    add_one_test_access_log,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": "write",
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": "read",
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    access_logs = [
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "own",
            "status_code": 201,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "own",
            "status_code": 201,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id1,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "write",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id2,
            "action": "read",
            "status_code": 200,
        },
        {
            "identity_id": str(current_user.user_id),
            "resource_id": resource_id1,
            "action": "read",
            "status_code": 200,
        },
    ]

    for log in access_logs:
        await add_one_test_access_log(log)

    async with AccessPolicyCRUD() as access_policy_crud:
        policies = await access_policy_crud.read_access_policies_for_identity(
            CurrentUserData(**current_user_data_admin), current_user.user_id
        )

    response = await async_client.get(
        f"/api/v1/access/log/identity/{str(current_user.user_id)}"
    )
    payload = response.json()

    assert response.status_code == 200
    assert len(payload) == 2

    for returned in payload:
        returned = AccessLogRead(**returned)
        assert returned.resource_id == current_user.user_id
        assert returned.resource_id != resource_id1
        assert returned.resource_id != resource_id2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(f"/api/v1/access/log/{resource_id1}/created")
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[0].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resource_with_only_write_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id1}/created")
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[0].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resource_with_only_read_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id1}/created")
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[0].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resource_without_access_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id1}/created")
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/created", json=[resource_id1, resource_id2, resource_id3]
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[0].time.isoformat() == payload[0]
    assert database_logs[1].time.isoformat() == payload[1]
    assert database_logs[4].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resources_with_write_permission_on_one_resource_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/created", json=[resource_id1, resource_id2, resource_id3]
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[0].time.isoformat() == payload[0]
    assert database_logs[1].time.isoformat() == payload[1]
    assert database_logs[4].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resources_with_read_permission_on_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/created", json=[resource_id1, resource_id2, resource_id3]
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[0].time.isoformat() == payload[0]
    assert database_logs[1].time.isoformat() == payload[1]
    assert database_logs[4].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_creation_datetime_for_resources_without_access_on_one_resource_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/created", json=[resource_id1, resource_id2, resource_id3]
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id1}/last-modified"
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[12].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read],
    indirect=True,
)
async def test_get_modification_datetime_is_creation_time_for_never_accessed_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_test_demo_resources,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    demo_resources = await add_test_demo_resources()

    response_modified = await async_client.get(
        f"/api/v1/access/log/{demo_resources[2].id}/last-modified"
    )
    payload_modified = response_modified.json()

    response_created = await async_client.get(
        f"/api/v1/access/log/{demo_resources[2].id}/created"
    )
    payload_created = response_created.json()

    assert response_modified.status_code == 200
    assert response_created.status_code == 200
    assert payload_modified == payload_created


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resource_with_only_write_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id1}/last-modified"
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[12].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resource_with_only_read_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id1,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id1}/last-modified"
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert payload == (database_logs[12].time).isoformat()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resource_without_access_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id1}/last-modified"
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-modified",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[12].time.isoformat() == payload[0]
    assert database_logs[13].time.isoformat() == payload[1]
    assert database_logs[15].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resources_with_write_permission_on_one_resource_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-modified",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[12].time.isoformat() == payload[0]
    assert database_logs[13].time.isoformat() == payload[1]
    assert database_logs[15].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resources_with_read_permission_on_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-modified",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[12].time.isoformat() == payload[0]
    assert database_logs[13].time.isoformat() == payload[1]
    assert database_logs[15].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_modification_datetime_for_resources_without_access_on_one_resource_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-modified",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_log_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id3,
        "identity_id": str(current_user.user_id),
        "action": Action.own,
    }
    await add_one_test_access_policy(policy)

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id3}/last-accessed"
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    returned = AccessLogRead(**payload)
    assert int(returned.id)
    assert returned.resource_id == database_logs[15].resource_id
    assert returned.identity_id == database_logs[15].identity_id
    assert returned.action == database_logs[15].action
    assert returned.status_code == database_logs[15].status_code
    assert returned.time == database_logs[15].time


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_log_for_resource_only_write_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id3,
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id3}/last-accessed"
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_log_for_resource_only_read_permission(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id3,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id3}/last-accessed"
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_log_for_resource_missing_access(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_logs

    response = await async_client.get(
        f"/api/v1/access/log/{resource_id3}/last-accessed"
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_datetime_for_resources(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.own,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-accessed",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[12].time.isoformat() == payload[0]
    assert database_logs[13].time.isoformat() == payload[1]
    assert database_logs[15].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_datetime_for_resources_with_read_and_write_access_only(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policies = [
        {
            "resource_id": resource_id1,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
        {
            "resource_id": resource_id2,
            "identity_id": str(current_user.user_id),
            "action": Action.write,
        },
        {
            "resource_id": resource_id3,
            "identity_id": str(current_user.user_id),
            "action": Action.read,
        },
    ]
    for policy in policies:
        await add_one_test_access_policy(policy)

    response = await async_client.post(
        "/api/v1/access/logs/last-accessed",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    database_logs = add_many_test_access_logs

    assert response.status_code == 200
    assert database_logs[12].time.isoformat() == payload[0]
    assert database_logs[13].time.isoformat() == payload[1]
    assert database_logs[15].time.isoformat() == payload[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_last_access_datetime_for_resources_without_access_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    response = await async_client.post(
        "/api/v1/access/logs/last-accessed",
        json=[resource_id1, resource_id2, resource_id3],
    )
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read, token_user1_read, token_user2_read],
    indirect=True,
)
async def test_get_access_count_for_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
    current_user_from_azure_token,
    mocked_provide_http_token_payload,
    add_one_test_access_policy,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": resource_id2,
        "identity_id": str(current_user.user_id),
        "action": Action.read,
    }
    await add_one_test_access_policy(policy)

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}/count")
    payload = response.json()

    assert response.status_code == 200
    assert int(payload) == 6


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [
        token_user1_read_write,
        token_user1_read,
        token_user2_read_write,
        token_user2_read,
    ],
    indirect=True,
)
async def test_get_access_count_for_resource_without_access_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_access_logs,
):
    """Tests GET access logs."""
    _ = app_override_provide_http_token_payload

    _ = add_many_test_access_logs

    response = await async_client.get(f"/api/v1/access/log/{resource_id2}/count")
    payload = response.json()

    assert response.status_code == 404
    assert payload == {"detail": "Access logs not found."}


# endregion: ## GET tests

# endregion: AccessLog tests


# region: Hierarchy tests

# region ## POST, GET and DELETE tests


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_adds_resource_hierarchy_and_gets_it(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    register_one_protected_child,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Tests if user can create a hierarchy."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    new_child_id = register_one_protected_child
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(new_child_id),
            "action": Action.own,
        }
    )

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{mocked_protected_resources[0].id}/child/{new_child_id}",
        params={"inherit": True},
    )

    assert response.status_code == 201
    created_hierarchy = ResourceHierarchyRead(**response.json())
    assert created_hierarchy.parent_id == mocked_protected_resources[0].id
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is True

    read_response = await async_client.get(
        "/api/v1/access/hierarchies",
        params={
            "parent-id": mocked_protected_resources[0].id,
            "child-id": new_child_id,
        },
    )

    assert read_response.status_code == 200
    assert len(read_response.json()) == 1
    read_hierarchy = ResourceHierarchyRead(**read_response.json()[0])
    assert read_hierarchy.parent_id == mocked_protected_resources[0].id
    assert read_hierarchy.child_id == new_child_id
    assert read_hierarchy.inherit is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_identity_hierarchy_and_remove_again(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    add_many_test_ueber_groups,
):
    """Tests adding user to an ueber-group."""
    _ = app_override_provide_http_token_payload

    existing_user = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    mocked_ueber_groups = await add_many_test_ueber_groups()

    edge_url = (
        f"/api/v1/access/hierarchy/{mocked_ueber_groups[1].id}/child/{existing_user.id}"
    )
    response = await async_client.post(
        edge_url, params={"inherit": True, "label": "member"}
    )

    assert response.status_code == 201
    created_ueber_group_membership = response.json()
    assert created_ueber_group_membership["parent_id"] == str(mocked_ueber_groups[1].id)
    assert created_ueber_group_membership["child_id"] == str(existing_user.id)
    assert created_ueber_group_membership["inherit"] is True
    assert created_ueber_group_membership["label"] == "member"
    assert "order" not in created_ueber_group_membership

    for invalid_label in ("", "Invalid", "two words", "under_score"):
        invalid_create = await async_client.post(
            edge_url, params={"label": invalid_label}
        )
        assert invalid_create.status_code == 422, invalid_create.text
        invalid_update = await async_client.put(edge_url, json={"label": invalid_label})
        assert invalid_update.status_code == 422, invalid_update.text

    second_user = await add_one_azure_test_user(1)  # type: ignore[call-arg]
    duplicate = await async_client.post(
        f"/api/v1/access/hierarchy/{mocked_ueber_groups[1].id}/child/{second_user.id}",
        params={"label": "member"},
    )
    assert duplicate.status_code == 409, duplicate.text
    renamed = await async_client.put(edge_url, json={"label": "renamed"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["label"] == "renamed"
    assert renamed.json()["inherit"] is True
    inheritance_only = await async_client.put(edge_url, json={"inherit": False})
    assert inheritance_only.status_code == 200, inheritance_only.text
    assert inheritance_only.json()["inherit"] is False
    assert inheritance_only.json()["label"] == "renamed"
    both = await async_client.put(edge_url, json={"inherit": True, "label": "member"})
    assert both.status_code == 200, both.text
    assert both.json()["inherit"] is True
    assert both.json()["label"] == "member"
    unchanged = await async_client.put(edge_url, json={})
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["inherit"] is True
    assert unchanged.json()["label"] == "member"
    for unexpected in (
        {"parent_id": str(uuid.uuid4())},
        {"child_id": str(uuid.uuid4())},
        {"clear-label": True},
    ):
        invalid = await async_client.put(edge_url, json=unexpected)
        assert invalid.status_code == 422, invalid.text
    legacy = await async_client.put(edge_url, params={"inherit": False})
    assert legacy.status_code == 422, legacy.text
    for parameter, value in (
        ("inherit", False),
        ("label", "member"),
        ("clear-label", True),
    ):
        legacy = await async_client.put(edge_url, params={parameter: value}, json={})
        assert legacy.status_code == 422, legacy.text
    cleared = await async_client.put(edge_url, json={"label": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["label"] is None
    assert cleared.json()["inherit"] is True

    ueber_group_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[1].id)}"
    )

    assert ueber_group_response.status_code == 200
    ueber_group = GroupRead(**ueber_group_response.json())
    assert len(ueber_group.users) == 1  # type: ignore[attr-defined]
    assert any(user.id == existing_user.id for user in ueber_group.users)  # type: ignore[attr-defined]

    # remove user from ueber group
    remove_response = await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[1].id)}/child/{existing_user.id}",
    )
    assert remove_response.status_code == 200

    ueber_group_after_delete_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[1].id)}"
    )

    assert ueber_group_after_delete_response.status_code == 200
    ueber_group_after_delete = GroupRead(**ueber_group_after_delete_response.json())
    assert len(ueber_group_after_delete.users) == 0  # type: ignore[attr-defined]
    assert all(user.id != existing_user.id for user in ueber_group_after_delete.users)  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_user_to_groups_without_inheritance(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_one_azure_test_user: List[User],
    add_many_test_groups,
):
    """Tests adding users to an ueber-group, group, sub-group, and sub-sub-group."""
    _ = app_override_provide_http_token_payload

    existing_user = await add_one_azure_test_user(0)  # type: ignore[call-arg]

    mocked_groups = await add_many_test_groups()

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_groups[1].id)}/child/{existing_user.id}?inherit=false"
    )

    assert response.status_code == 201
    created_hierarchy = response.json()
    assert created_hierarchy["parent_id"] == str(mocked_groups[1].id)
    assert created_hierarchy["child_id"] == str(existing_user.id)
    assert created_hierarchy["inherit"] is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_group_to_ueber_group(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_ueber_groups,
    add_many_test_groups,
):
    """Tests adding groups to an ueber-group."""
    _ = app_override_provide_http_token_payload

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()

    hierarchy_response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[2].id)}/child/{str(mocked_groups[1].id)}"
    )

    assert hierarchy_response.status_code == 201
    created_hierarchy = hierarchy_response.json()
    assert created_hierarchy["parent_id"] == str(mocked_ueber_groups[2].id)
    assert created_hierarchy["child_id"] == str(mocked_groups[1].id)

    # add another group to the ueber-group:
    await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[2].id)}/child/{str(mocked_groups[3].id)}"
    )

    ueber_group_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[2].id)}"
    )

    assert ueber_group_response.status_code == 200
    ueber_group = GroupRead(**ueber_group_response.json())
    assert len(ueber_group.child_groups) == 2  # type: ignore[attr-defined]
    assert any(group.id == mocked_groups[1].id for group in ueber_group.child_groups)  # type: ignore[attr-defined]
    assert any(group.id == mocked_groups[3].id for group in ueber_group.child_groups)  # type: ignore[attr-defined]

    # remove a group from the ueber-group:
    remove_response = await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[2].id)}/child/{str(mocked_groups[1].id)}"
    )
    assert remove_response.status_code == 200

    ueber_group_after_delete_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[2].id)}"
    )

    assert ueber_group_after_delete_response.status_code == 200
    ueber_group_after_delete = GroupRead(**ueber_group_after_delete_response.json())
    assert len(ueber_group_after_delete.child_groups) == 1  # type: ignore[attr-defined]
    assert all(
        group.id != mocked_groups[1].id for group in ueber_group_after_delete.child_groups  # type: ignore[attr-defined]
    )
    assert any(
        group.id == mocked_groups[3].id for group in ueber_group_after_delete.child_groups  # type: ignore[attr-defined]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_sub_group_to_group(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_groups,
    add_many_test_sub_groups,
):
    """Tests adding groups to an ueber-group."""
    _ = app_override_provide_http_token_payload

    mocked_groups = await add_many_test_groups()
    mocked_sub_groups = await add_many_test_sub_groups()

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_groups[0].id)}/child/{str(mocked_sub_groups[3].id)}"
    )

    assert response.status_code == 201
    created_hierarchy = response.json()
    assert created_hierarchy["parent_id"] == str(mocked_groups[0].id)
    assert created_hierarchy["child_id"] == str(mocked_sub_groups[3].id)

    group_response = await async_client.get(f"/api/v1/group/{str(mocked_groups[0].id)}")

    assert group_response.status_code == 200
    group = GroupRead(**group_response.json())
    assert any(
        sub_group.id == mocked_sub_groups[3].id for sub_group in group.child_groups  # type: ignore[attr-defined]
    )

    # add another sub_group to the group:
    await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_groups[0].id)}/child/{str(mocked_sub_groups[0].id)}"
    )

    group_response = await async_client.get(f"/api/v1/group/{str(mocked_groups[0].id)}")

    assert group_response.status_code == 200
    group = GroupRead(**group_response.json())
    assert len(group.child_groups) == 2  # type: ignore[attr-defined]
    assert any(
        sub_group.id == mocked_sub_groups[3].id for sub_group in group.child_groups  # type: ignore[attr-defined]
    )
    assert any(
        sub_group.id == mocked_sub_groups[0].id for sub_group in group.child_groups  # type: ignore[attr-defined]
    )

    # remove a sub_group from the group:
    remove_response = await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_groups[0].id)}/child/{str(mocked_sub_groups[0].id)}"
    )
    assert remove_response.status_code == 200

    group_after_delete_response = await async_client.get(
        f"/api/v1/group/{str(mocked_groups[0].id)}"
    )

    assert group_after_delete_response.status_code == 200
    group_after_delete = GroupRead(**group_after_delete_response.json())
    assert len(group_after_delete.child_groups) == 1  # type: ignore[attr-defined]
    assert all(
        sub_group.id != mocked_sub_groups[0].id
        for sub_group in group_after_delete.child_groups  # type: ignore[attr-defined]
    )
    assert any(
        sub_group.id == mocked_sub_groups[3].id
        for sub_group in group_after_delete.child_groups  # type: ignore[attr-defined]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_sub_sub_group_to_sub_group(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_sub_groups,
    add_many_test_sub_sub_groups,
):
    """Tests adding groups to an ueber-group."""
    _ = app_override_provide_http_token_payload

    mocked_sub_groups = await add_many_test_sub_groups()
    mocked_sub_sub_groups = await add_many_test_sub_sub_groups()

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_sub_groups[4].id)}/child/{str(mocked_sub_sub_groups[4].id)}"
    )

    assert response.status_code == 201
    created_hierarchy = response.json()
    assert created_hierarchy["parent_id"] == str(mocked_sub_groups[4].id)
    assert created_hierarchy["child_id"] == str(mocked_sub_sub_groups[4].id)

    sub_group_response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_groups[4].id)}"
    )

    assert sub_group_response.status_code == 200
    sub_group = GroupRead(**sub_group_response.json())
    assert any(
        sub_sub_group.id == mocked_sub_sub_groups[4].id
        for sub_sub_group in sub_group.child_groups  # type: ignore[attr-defined]
    )

    # add another sub_sub_group to the sub_group:
    await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_sub_groups[4].id)}/child/{str(mocked_sub_sub_groups[3].id)}"
    )

    sub_group_response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_groups[4].id)}"
    )

    assert sub_group_response.status_code == 200
    sub_group = GroupRead(**sub_group_response.json())
    assert len(sub_group.child_groups) == 2  # type: ignore[attr-defined]
    assert any(
        sub_sub_group.id == mocked_sub_sub_groups[3].id
        for sub_sub_group in sub_group.child_groups  # type: ignore[attr-defined]
    )
    assert any(
        sub_sub_group.id == mocked_sub_sub_groups[4].id
        for sub_sub_group in sub_group.child_groups  # type: ignore[attr-defined]
    )

    # remove a sub_sub_group from the sub_group:
    remove_response = await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_sub_groups[4].id)}/child/{str(mocked_sub_sub_groups[4].id)}"
    )
    assert remove_response.status_code == 200

    sub_group_after_delete_response = await async_client.get(
        f"/api/v1/group/{str(mocked_sub_groups[4].id)}"
    )

    assert sub_group_after_delete_response.status_code == 200
    sub_group_after_delete = GroupRead(**sub_group_after_delete_response.json())
    assert len(sub_group_after_delete.child_groups) == 1  # type: ignore[attr-defined]
    assert all(
        sub_sub_group.id != mocked_sub_sub_groups[4].id
        for sub_sub_group in sub_group_after_delete.child_groups  # type: ignore[attr-defined]
    )
    assert any(
        sub_sub_group.id == mocked_sub_sub_groups[3].id
        for sub_sub_group in sub_group_after_delete.child_groups  # type: ignore[attr-defined]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_different_group_categories_to_ueber_group(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_ueber_groups,
    add_many_test_sub_groups,
    add_many_test_sub_sub_groups,
):
    """Tests adding groups to an ueber-group."""
    _ = app_override_provide_http_token_payload

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_sub_groups = await add_many_test_sub_groups()
    mocked_sub_sub_groups = await add_many_test_sub_sub_groups()

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[1].id)}/child/{str(mocked_sub_groups[2].id)}"
    )

    assert response.status_code == 201, response.text
    assert response.json()["child_id"] == str(mocked_sub_groups[2].id)

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[1].id)}/child/{str(mocked_sub_sub_groups[3].id)}"
    )

    assert response.status_code == 201, response.text
    assert response.json()["child_id"] == str(mocked_sub_sub_groups[3].id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
@pytest.mark.parametrize(
    "hierarchy, model, entity_type",
    [
        (ResourceHierarchy, ProtectedResource, ResourceType.protected_resource),
        (IdentityHierarchy, User, IdentityType.user),
    ],
    ids=["resource", "identity"],
)
@pytest.mark.parametrize("bulk", [False, True], ids=["single", "bulk"])
async def test_hierarchy_endpoints_reject_cycles(
    async_client,
    app_override_provide_http_token_payload,
    register_one_resource,
    get_async_test_session,
    monkeypatch,
    hierarchy,
    model,
    entity_type,
    bulk,
):
    monkeypatch.setitem(hierarchy.relations, entity_type, [entity_type])
    node_ids = [uuid.uuid4() for _ in range(3)]
    for node_id in node_ids:
        await register_one_resource(node_id, model)
    session = get_async_test_session
    session.add_all(
        [
            hierarchy(parent_id=node_ids[0], child_id=node_ids[1], inherit=False),
            hierarchy(parent_id=node_ids[1], child_id=node_ids[2], inherit=False),
        ]
    )
    await session.commit()

    parent_id, child_id = node_ids[2], node_ids[0]
    if bulk:
        response = await async_client.post(
            "/api/v1/access/hierarchies",
            json=[{"parent_id": str(parent_id), "child_id": str(child_id)}],
        )
    else:
        response = await async_client.post(
            f"/api/v1/access/hierarchy/{parent_id}/child/{child_id}"
        )

    assert response.status_code == 409
    assert response.json() == {"detail": "Hierarchy cycle detected."}
    assert await session.get(hierarchy, (parent_id, child_id)) is None

    if not bulk:
        self_link = await async_client.post(
            f"/api/v1/access/hierarchy/{parent_id}/child/{parent_id}"
        )
        assert self_link.status_code == 409
        assert self_link.json() == {"detail": "Hierarchy cycle detected."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_add_different_group_categories_to_group(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_test_ueber_groups,
    add_many_test_groups,
    add_many_test_sub_sub_groups,
):
    """Tests adding groups to an ueber-group."""
    _ = app_override_provide_http_token_payload

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()
    mocked_sub_sub_groups = await add_many_test_sub_sub_groups()

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_groups[2].id)}/child/{str(mocked_sub_sub_groups[3].id)}"
    )

    assert response.status_code == 201, response.text
    assert response.json()["child_id"] == str(mocked_sub_sub_groups[3].id)

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{str(mocked_ueber_groups[1].id)}/child/{str(mocked_sub_sub_groups[3].id)}"
    )

    assert response.status_code == 201, response.text
    assert response.json()["parent_id"] == str(mocked_ueber_groups[1].id)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_bulk_add_identity_hierarchies_get_bulk_and_bulk_remove(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    add_many_azure_test_users: List[User],
    add_many_test_ueber_groups,
    add_many_test_groups,
    add_many_test_sub_groups,
    add_many_test_sub_sub_groups,
):
    """Tests bulk adding identity hierarchies and bulk removing them."""
    _ = app_override_provide_http_token_payload

    existing_users = await add_many_azure_test_users()  # type: ignore[call-arg]

    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()
    mocked_sub_groups = await add_many_test_sub_groups()
    mocked_sub_sub_groups = await add_many_test_sub_sub_groups()
    hierarchies = []
    for group in mocked_groups:
        hierarchies.append(
            {
                "parent_id": str(mocked_ueber_groups[1].id),
                "child_id": str(group.id),
                "inherit": True,
            }
        )
    for user in existing_users:
        hierarchies.append(
            {
                "parent_id": str(mocked_ueber_groups[1].id),
                "child_id": str(user.id),
                "inherit": True,
            }
        )
    for sub_group in mocked_sub_groups:
        hierarchies.append(
            {
                "parent_id": str(mocked_groups[3].id),
                "child_id": str(sub_group.id),
                "inherit": True,
            }
        )
    for user in existing_users:
        hierarchies.append(
            {
                "parent_id": str(mocked_groups[3].id),
                "child_id": str(user.id),
                "inherit": True,
            }
        )
    for sub_sub_group in mocked_sub_sub_groups:
        hierarchies.append(
            {
                "parent_id": str(mocked_sub_groups[4].id),
                "child_id": str(sub_sub_group.id),
                "inherit": True,
            }
        )
    for user in existing_users:
        hierarchies.append(
            {
                "parent_id": str(mocked_sub_groups[2].id),
                "child_id": str(user.id),
                "inherit": True,
            }
        )
    for user in existing_users:
        hierarchies.append(
            {
                "parent_id": str(mocked_sub_sub_groups[0].id),
                "child_id": str(user.id),
                "inherit": True,
            }
        )
    response = await async_client.post(
        "/api/v1/access/hierarchies",
        json=hierarchies,
    )

    assert response.status_code == 201
    created_relationships = response.json()
    assert len(created_relationships) == len(hierarchies)
    for created_relationship, hierarchy in zip(created_relationships, hierarchies):
        assert created_relationship["parent_id"] == hierarchy["parent_id"]
        assert created_relationship["child_id"] == hierarchy["child_id"]
        assert created_relationship["inherit"] is True

    ueber_group_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[1].id)}"
    )

    assert ueber_group_response.status_code == 200
    ueber_group = GroupRead(**ueber_group_response.json())
    assert len(ueber_group.users) == 5  # type: ignore[attr-defined]
    assert all(
        user.id in [existing_user.id for existing_user in existing_users]
        for user in ueber_group.users  # type: ignore[attr-defined]
    )

    # read one specific user in ueber group before deletion
    specific_user_response = await async_client.get(
        "/api/v1/access/hierarchies",
        params={
            "parent-id": str(mocked_ueber_groups[1].id),
            "child-id": str(existing_users[0].id),
        },
    )
    assert specific_user_response.status_code == 200
    specific_user = specific_user_response.json()
    assert len(specific_user) == 1
    assert specific_user[0]["parent_id"] == str(mocked_ueber_groups[1].id)
    assert specific_user[0]["child_id"] == str(existing_users[0].id)
    assert specific_user[0]["inherit"] is True

    # read all users in ueber group before deletion
    ueber_group_response = await async_client.get(
        "/api/v1/access/hierarchies",
        params={"parent-id": str(mocked_ueber_groups[1].id)},
    )
    assert ueber_group_response.status_code == 200
    ueber_group_children = ueber_group_response.json()
    assert (
        len(ueber_group_children) == 9
    )  # 5 users directly in ueber group, 4 groups in ueber group
    child_ids = {str(child["child_id"]) for child in ueber_group_children}
    expected_user_ids = {str(existing_user.id) for existing_user in existing_users}
    expected_group_ids = {str(group.id) for group in mocked_groups}
    assert child_ids == (expected_user_ids | expected_group_ids)
    assert all(child["inherit"] is True for child in ueber_group_children)

    # get the user id form the user with azure_user_id
    # being equal to the azure_user_id from many_azure_test_users[3],
    # as this one doesn't have any azure_groups
    user_id_without_azure_groups = next(
        user.id
        for user in existing_users
        if user.azure_user_id == uuid.UUID(many_test_azure_users[3]["azure_user_id"])
    )

    # read all memberships for a user before deletion
    user_membership_response = await async_client.get(
        "/api/v1/access/hierarchies",
        params={
            "child-id": str(user_id_without_azure_groups)
        },  # existing_users[3] is not member of any azure groups.
    )

    assert user_membership_response.status_code == 200
    user_memberships = user_membership_response.json()
    assert (
        len(user_memberships) == 4
    )  # user is member of ueber group, group, and sub-group
    assert any(
        membership["parent_id"] == str(mocked_ueber_groups[1].id)
        for membership in user_memberships
    )
    assert any(
        membership["parent_id"] == str(mocked_groups[3].id)
        for membership in user_memberships
    )
    assert any(
        membership["parent_id"] == str(mocked_sub_groups[2].id)
        for membership in user_memberships
    )
    assert all(membership["inherit"] is True for membership in user_memberships)

    # bulk remove users from ueber group
    remove_response = await async_client.request(
        "delete",
        "/api/v1/access/hierarchies",
        json=hierarchies,
    )
    assert remove_response.status_code == 200
    assert remove_response.json() == len(hierarchies)

    ueber_group_after_delete_response = await async_client.get(
        f"/api/v1/group/{str(mocked_ueber_groups[1].id)}"
    )

    assert ueber_group_after_delete_response.status_code == 200
    ueber_group_after_delete = GroupRead(**ueber_group_after_delete_response.json())
    assert len(ueber_group_after_delete.users) == 0  # type: ignore[attr-defined]
    assert any(
        user.id not in [existing_user.id for existing_user in existing_users[0:2]]
        for user in ueber_group.users  # type: ignore[attr-defined]
    )
    expected_ids = [existing_user.id for existing_user in existing_users[2:]]
    ueber_group_user_ids = [user.id for user in ueber_group.users]  # type: ignore[attr-defined]
    assert all(user_id in ueber_group_user_ids for user_id in expected_ids)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_adds_hierarchy_without_access_to_parent_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    register_one_protected_child,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    new_child_id = register_one_protected_child
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(new_child_id),
            "action": Action.own,
        }
    )

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{mocked_protected_resources[0].id}/child/{new_child_id}",
        params={"inherit": True},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_adds_hierarchy_without_access_to_child_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    register_one_protected_child,
):
    """Tests if missing permission for child resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )

    new_child_id = register_one_protected_child

    response = await async_client.post(
        f"/api/v1/access/hierarchy/{mocked_protected_resources[0].id}/child/{new_child_id}",
        params={"inherit": True},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden."}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_adds_hierarchies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    register_one_resource,
    current_user_from_azure_token,
    add_one_test_access_policy,
):
    """Tests if bulk creation of hierarchies is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )

    new_child_ids = []
    for _ in range(2):
        new_child_id = uuid.uuid4()
        await register_one_resource(new_child_id, ProtectedChild)
        new_child_ids.append(new_child_id)
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": str(new_child_id),
                "action": Action.own,
            }
        )

    hierarchies = [
        {
            "parent_id": str(mocked_protected_resources[0].id),
            "child_id": str(new_child_ids[0]),
            "inherit": True,
        },
        {
            "parent_id": str(mocked_protected_resources[0].id),
            "child_id": str(new_child_ids[1]),
            "inherit": False,
        },
    ]

    response = await async_client.post("/api/v1/access/hierarchies", json=hierarchies)

    assert response.status_code == 201
    created_hierarchies = response.json()
    for created_hierarchy, idx in zip(
        created_hierarchies, range(len(created_hierarchies))
    ):
        created_hierarchy = ResourceHierarchyRead(**created_hierarchy)
        assert created_hierarchy.parent_id == mocked_protected_resources[0].id
        assert created_hierarchy.child_id in new_child_ids
        assert created_hierarchy.inherit == hierarchies[idx]["inherit"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_adds_both_resource_and_identity_hierarchies(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    register_one_resource,
    add_many_test_ueber_groups,
    add_many_test_groups,
):
    """Tests if bulk creation of hierarchies is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )

    new_child_ids = []
    for _ in range(2):
        new_child_id = uuid.uuid4()
        await register_one_resource(new_child_id, ProtectedChild)
        new_child_ids.append(new_child_id)

    hierarchies = [
        {
            "parent_id": str(mocked_protected_resources[0].id),
            "child_id": str(new_child_ids[0]),
            "inherit": True,
        },
        {
            "parent_id": str(mocked_protected_resources[0].id),
            "child_id": str(new_child_ids[1]),
            "inherit": False,
        },
    ]
    mocked_ueber_groups = await add_many_test_ueber_groups()
    mocked_groups = await add_many_test_groups()
    for group in mocked_groups:
        hierarchies.append(
            {
                "parent_id": str(mocked_ueber_groups[2].id),
                "child_id": str(group.id),
                "inherit": True,
            }
        )

    response = await async_client.post("/api/v1/access/hierarchies", json=hierarchies)

    assert response.status_code == 201
    created_hierarchies = response.json()
    for created_hierarchy, hierarchy, idx in zip(
        created_hierarchies, hierarchies, range(len(created_hierarchies))
    ):
        # IdentityHierarchy does not have a field order,
        # otherwise the same as ResourceHierarchy,
        # so we can use the same model for both here:
        if idx < 2:
            created_hierarchy = ResourceHierarchyRead(**created_hierarchy)
            assert isinstance(created_hierarchy.order, int)
        else:
            created_hierarchy = IdentityHierarchyRead(**created_hierarchy)
        assert created_hierarchy.parent_id == uuid.UUID(hierarchy["parent_id"])
        assert created_hierarchy.child_id == uuid.UUID(hierarchy["child_id"])
        assert created_hierarchy.inherit == hierarchy["inherit"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write],
    indirect=True,
)
async def test_admin_adds_resource_to_identity_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    add_many_test_protected_resources,
    add_many_test_groups,
):
    """Tests if bulk creation of hierarchies is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )

    mocked_groups = await add_many_test_groups()

    try:
        await async_client.post(
            f"/api/v1/access/hierarchy/{str(mocked_groups[0].id)}/child/{str(mocked_protected_resources[0].id)}"
        )
    except ValueError as error:
        assert str(error) == "Mixed entity types are not allowed."
    else:
        pytest.fail("Expected ValueError was not raised.")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_admin_removes_a_child_resource_from_a_parent_protected_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )
    mocked_protected_children = await add_many_test_protected_children()

    current_test_user = current_test_user

    first_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[0].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert first_child.parent_id == mocked_protected_resources[0].id
    assert first_child.child_id == mocked_protected_children[0].id
    assert first_child.inherit is False

    policy_first_child = {
        "resource_id": str(first_child.child_id),
        "identity_id": current_test_user.user_id,
        "action": "own",
    }
    await add_one_test_access_policy(policy_first_child)

    second_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[1].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert second_child.parent_id == mocked_protected_resources[0].id
    assert second_child.child_id == mocked_protected_children[1].id
    assert second_child.inherit is False

    policy_second_child = {
        "resource_id": str(second_child.child_id),
        "identity_id": current_test_user.user_id,
        "action": "own",
    }
    await add_one_test_access_policy(policy_second_child)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[0].id)}",
    )
    assert response.status_code == 200
    read_protected_resource = response.json()
    modelled_protected_resource = ProtectedResourceRead(**read_protected_resource)

    assert modelled_protected_resource.id == mocked_protected_resources[0].id  # type: ignore[attr-defined]
    assert modelled_protected_resource.name == mocked_protected_resources[0].name  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.description  # type: ignore[attr-defined]
        == mocked_protected_resources[0].description
    )
    assert len(modelled_protected_resource.protected_children) == 2  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.protected_children[0].id  # type: ignore[attr-defined]
        == mocked_protected_children[0].id
    )
    assert (
        modelled_protected_resource.protected_children[0].title  # type: ignore[attr-defined]
        == mocked_protected_children[0].title
    )
    assert (
        modelled_protected_resource.protected_children[1].id  # type: ignore[attr-defined]
        == mocked_protected_children[1].id
    )
    assert (
        modelled_protected_resource.protected_children[1].title  # type: ignore[attr-defined]
        == mocked_protected_children[1].title
    )

    # deleting second child:
    await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_protected_resources[0].id)}/child/{str(mocked_protected_children[1].id)}",
    )

    # first child remains:
    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[0].id)}",
    )
    assert response.status_code == 200
    read_protected_resource = response.json()
    modelled_protected_resource = ProtectedResourceRead(**read_protected_resource)

    assert modelled_protected_resource.id == mocked_protected_resources[0].id  # type: ignore[attr-defined]
    assert modelled_protected_resource.name == mocked_protected_resources[0].name  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.description  # type: ignore[attr-defined]
        == mocked_protected_resources[0].description
    )
    assert len(modelled_protected_resource.protected_children) == 1  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.protected_children[0].id  # type: ignore[attr-defined]
        == mocked_protected_children[0].id
    )
    assert (
        modelled_protected_resource.protected_children[0].title  # type: ignore[attr-defined]
        == mocked_protected_children[0].title
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_removes_a_child_resource_from_a_parent_protected_resource(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )
    mocked_protected_children = await add_many_test_protected_children()

    current_test_user = current_test_user

    first_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[0].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert first_child.parent_id == mocked_protected_resources[0].id
    assert first_child.child_id == mocked_protected_children[0].id
    assert first_child.inherit is False

    policy_first_child = {
        "resource_id": str(first_child.child_id),
        "identity_id": current_test_user.user_id,
        "action": "own",
    }
    await add_one_test_access_policy(policy_first_child)

    second_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[1].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert second_child.parent_id == mocked_protected_resources[0].id
    assert second_child.child_id == mocked_protected_children[1].id
    assert second_child.inherit is False

    policy_second_child = {
        "resource_id": str(second_child.child_id),
        "identity_id": current_test_user.user_id,
        "action": "own",
    }
    await add_one_test_access_policy(policy_second_child)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[0].id)}",
    )
    assert response.status_code == 200
    read_protected_resource = response.json()
    modelled_protected_resource = ProtectedResourceRead(**read_protected_resource)

    assert modelled_protected_resource.id == mocked_protected_resources[0].id  # type: ignore[attr-defined]
    assert modelled_protected_resource.name == mocked_protected_resources[0].name  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.description  # type: ignore[attr-defined]
        == mocked_protected_resources[0].description
    )
    assert len(modelled_protected_resource.protected_children) == 2  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.protected_children[0].id  # type: ignore[attr-defined]
        == mocked_protected_children[0].id
    )
    assert (
        modelled_protected_resource.protected_children[0].title  # type: ignore[attr-defined]
        == mocked_protected_children[0].title
    )
    assert (
        modelled_protected_resource.protected_children[1].id  # type: ignore[attr-defined]
        == mocked_protected_children[1].id
    )
    assert (
        modelled_protected_resource.protected_children[1].title  # type: ignore[attr-defined]
        == mocked_protected_children[1].title
    )

    # deleting second child:
    await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_protected_resources[0].id)}/child/{str(mocked_protected_children[1].id)}",
    )

    # first child remains:
    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[0].id)}",
    )
    assert response.status_code == 200
    read_protected_resource = response.json()
    modelled_protected_resource = ProtectedResourceRead(**read_protected_resource)

    assert modelled_protected_resource.id == mocked_protected_resources[0].id  # type: ignore[attr-defined]
    assert modelled_protected_resource.name == mocked_protected_resources[0].name  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.description  # type: ignore[attr-defined]
        == mocked_protected_resources[0].description
    )
    assert len(modelled_protected_resource.protected_children) == 1  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.protected_children[0].id  # type: ignore[attr-defined]
        == mocked_protected_children[0].id
    )
    assert (
        modelled_protected_resource.protected_children[0].title  # type: ignore[attr-defined]
        == mocked_protected_children[0].title
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_removes_a_child_resource_from_a_parent_protected_resource_missing_access_to_child(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )
    mocked_protected_children = await add_many_test_protected_children()

    current_test_user = current_test_user

    first_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[0].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert first_child.parent_id == mocked_protected_resources[0].id
    assert first_child.child_id == mocked_protected_children[0].id
    assert first_child.inherit is False

    policy_first_child = {
        "resource_id": str(first_child.child_id),
        "identity_id": current_test_user.user_id,
        "action": "own",
    }
    await add_one_test_access_policy(policy_first_child)

    second_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[1].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert second_child.parent_id == mocked_protected_resources[0].id
    assert second_child.child_id == mocked_protected_children[1].id
    assert second_child.inherit is False

    # policy_second_child = {
    #     "resource_id": str(second_child.child_id),
    #     "identity_id": current_test_user.user_id,
    #     "action": "own",
    # }
    # await add_one_test_access_policy(policy_second_child)

    response = await async_client.get(
        f"/api/v1/protected/resource/{str(mocked_protected_resources[0].id)}",
    )
    assert response.status_code == 200
    read_protected_resource = response.json()
    modelled_protected_resource = ProtectedResourceRead(**read_protected_resource)

    assert modelled_protected_resource.id == mocked_protected_resources[0].id  # type: ignore[attr-defined]
    assert modelled_protected_resource.name == mocked_protected_resources[0].name  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.description  # type: ignore[attr-defined]
        == mocked_protected_resources[0].description
    )
    assert len(modelled_protected_resource.protected_children) == 1  # type: ignore[attr-defined]
    assert (
        modelled_protected_resource.protected_children[0].id  # type: ignore[attr-defined]
        == mocked_protected_children[0].id
    )
    assert (
        modelled_protected_resource.protected_children[0].title  # type: ignore[attr-defined]
        == mocked_protected_children[0].title
    )

    # deleting second child fails:
    response = await async_client.delete(
        f"/api/v1/access/hierarchy/{str(mocked_protected_resources[0].id)}/child/{str(mocked_protected_children[1].id)}",
    )
    assert response.status_code == 200
    assert response.json() == 0


# endregion ## POST, GET and DELETE tests


# region PUT and move tests


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_admin_read_write, token_user1_read_write],
    indirect=True,
)
async def test_update_protected_child_relationship_to_parent(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_test_user,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
):
    """Tests if missing permission for parent resource is handled correctly."""
    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources(
        mocked_provide_http_token_payload
    )
    mocked_protected_children = await add_many_test_protected_children(
        mocked_provide_http_token_payload
    )

    current_test_user = current_test_user

    first_child = await add_one_parent_child_resource_relationship(
        child_id=mocked_protected_children[0].id,
        parent_id=mocked_protected_resources[0].id,
        type=ResourceType.protected_child,
    )
    assert first_child.parent_id == mocked_protected_resources[0].id
    assert first_child.child_id == mocked_protected_children[0].id
    assert first_child.inherit is False

    # updating the relationship to inherit:
    response = await async_client.put(
        f"/api/v1/access/hierarchy/{str(mocked_protected_resources[0].id)}/child/{str(mocked_protected_children[0].id)}",
        json={"inherit": True},
    )
    assert response.status_code == 200
    updated_hierarchy = ResourceHierarchyRead(**response.json())
    assert updated_hierarchy.parent_id == mocked_protected_resources[0].id
    assert updated_hierarchy.child_id == mocked_protected_children[0].id
    assert updated_hierarchy.inherit is True


@pytest.mark.anyio
async def test_update_hierarchy_requires_authentication(async_client: AsyncClient):
    response = await async_client.put(
        f"/api/v1/access/hierarchy/{uuid.uuid4()}/child/{uuid.uuid4()}",
        json={"inherit": True},
    )
    assert response.status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_update_hierarchy_without_write_access_fails(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    register_one_protected_child,
    add_one_parent_child_resource_relationship,
):
    await current_user_from_azure_token(mocked_provide_http_token_payload)
    relationship = await add_one_parent_child_resource_relationship(
        register_one_protected_child
    )
    response = await async_client.put(
        f"/api/v1/access/hierarchy/{relationship.parent_id}/child/{relationship.child_id}",
        json={"inherit": True},
    )
    assert response.status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_down_insert_before(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[1].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[4].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/before?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[3].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[4].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[5].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_up_insert_before(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[5].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[2].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[5].id)}/before?other-child-id={str(mocked_protected_children[2].id)}"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[5].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[3].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[4].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_down_insert_after(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[1].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[4].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/after?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[3].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[4].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[5].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_up_insert_after(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[5].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[2].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[5].id)}/after?other-child-id={str(mocked_protected_children[2].id)}"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[5].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[3].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[4].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_to_start(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[3].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[3].id)}/start"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[3].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[4].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[5].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_order_to_end(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.connect,
    }
    await add_one_test_access_policy(policy)

    policy = {
        "resource_id": str(mocked_protected_children[3].id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[3].id)}/end"
    )
    payload_moving = response_moving.json()

    assert response_moving.status_code == 201
    assert payload_moving is None

    # Assert the new order of the children:
    response_new_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent_new = ProtectedResourceRead(**response_new_parent.json())

    assert parent_new.protected_children[0].id == mocked_protected_children[0].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[0].title == mocked_protected_children[0].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].id == mocked_protected_children[1].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[1].title == mocked_protected_children[1].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].id == mocked_protected_children[2].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[2].title == mocked_protected_children[2].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].id == mocked_protected_children[4].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[3].title == mocked_protected_children[4].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].id == mocked_protected_children[5].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[4].title == mocked_protected_children[5].title  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].id == mocked_protected_children[3].id  # type: ignore[attr-defined]
    assert parent_new.protected_children[5].title == mocked_protected_children[3].title  # type: ignore[attr-defined]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_missing_access_to_children(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=False,
        )

    parent_resource_id = mocked_protected_resources[0].id

    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Move the order of a protected child forward:
    response_moving_before = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/before?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving_before = response_moving_before.json()

    assert response_moving_before.status_code == 403
    assert payload_moving_before == {"detail": "Forbidden."}

    # Move the order of a protected child forward:
    response_moving_after = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/after?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving_after = response_moving_after.json()

    assert response_moving_after.status_code == 403
    assert payload_moving_after == {"detail": "Forbidden."}

    # Assert the order of the children is unchanged:
    response_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent = ProtectedResourceRead(**response_parent.json())

    for parent_child, mocked_protected_child in zip(
        parent.protected_children, mocked_protected_children  # type: ignore[attr-defined]
    ):
        assert parent_child.id == mocked_protected_child.id
        assert parent_child.title == mocked_protected_child.title


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload",
    [token_user1_read_write],
    indirect=True,
)
async def test_user_moves_child_missing_access_to_parent(
    async_client: AsyncClient,
    app_override_provide_http_token_payload: FastAPI,
    mocked_provide_http_token_payload,
    current_user_from_azure_token,
    add_one_test_access_policy,
    add_many_test_protected_resources,
    add_many_test_protected_children,
    add_one_parent_child_resource_relationship,
):
    """Tests if children get reordered and returned correctly from read afterwards."""

    _ = app_override_provide_http_token_payload

    mocked_protected_resources = await add_many_test_protected_resources()
    mocked_protected_children = await add_many_test_protected_children()

    for protected_child in mocked_protected_children:
        await add_one_parent_child_resource_relationship(
            child_id=protected_child.id,
            parent_id=mocked_protected_resources[0].id,
            inherit=True,
        )

    parent_resource_id = mocked_protected_resources[0].id

    # Move the order of a protected child forward:
    response_moving_before = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/before?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving_before = response_moving_before.json()

    assert response_moving_before.status_code == 403
    assert payload_moving_before == {"detail": "Forbidden."}

    # Move the order of a protected child forward:
    response_moving_after = await async_client.post(
        f"/api/v1/access/hierarchy/{str(parent_resource_id)}/move/{str(mocked_protected_children[1].id)}/after?other-child-id={str(mocked_protected_children[4].id)}"
    )
    payload_moving_after = response_moving_after.json()

    assert response_moving_after.status_code == 403
    assert payload_moving_after == {"detail": "Forbidden."}

    # Give access rights after moving attempt to check if the parent is unchanged:
    current_user = await current_user_from_azure_token(
        mocked_provide_http_token_payload
    )
    policy = {
        "resource_id": str(parent_resource_id),
        "identity_id": str(current_user.user_id),
        "action": Action.write,
    }
    await add_one_test_access_policy(policy)

    # Assert the order of the children is unchanged:
    response_parent = await async_client.get(
        f"/api/v1/protected/resource/{str(parent_resource_id)}",
    )
    parent = ProtectedResourceRead(**response_parent.json())

    for parent_child, mocked_protected_child in zip(
        parent.protected_children, mocked_protected_children  # type: ignore[attr-defined]
    ):
        assert parent_child.id == mocked_protected_child.id
        assert parent_child.title == mocked_protected_child.title


# endregion: PUT and move tests


# endregion: Hierarchy tests
