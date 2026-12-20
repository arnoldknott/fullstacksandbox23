import asyncio
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import select, text
from sqlmodel.ext.asyncio.session import AsyncSession

from core.types import Action, CurrentUserData, IdentityType, ResourceType
from core.databases import get_async_session
from crud.transactions import hierarchy_transaction
from crud.access import (
    AccessLoggingCRUD,
    AccessPolicyCRUD,
    IdentityHierarchyCRUD,
    ResourceHierarchyCRUD,
)
from models.access import (
    AccessLogCreate,
    AccessPolicy,
    AccessPolicyCreate,
    AccessPolicyDelete,
    AccessPolicyUpdate,
    BaseHierarchyUpdate,
    IdentityHierarchy,
    ResourceHierarchy,
)
from models.demo_resource import DemoResource
from models.identity import AzureGroup, Group, User
from models.protected_resource import ProtectedResource
from tests.utils import (
    child_identity_id1,
    child_identity_id4,
    child_identity_id5,
    child_identity_id9,
    child_resource_id1,
    child_resource_id2,
    child_resource_id4,
    child_resource_id7,
    child_resource_id8,
    child_resource_id10,
    current_user_data_admin,
    current_user_data_user1,
    current_user_data_user2,
    current_user_data_user3,
    identity_id_group1,
    identity_id_group2,
    identity_id_group3,
    identity_id_user1,
    identity_id_user2,
    many_resource_ids,
    many_test_child_identities,
    many_test_child_resource_entities,
    many_test_policies,
    one_test_policy_own,
    one_test_policy_public_read,
    one_test_policy_public_write,
    one_test_policy_read,
    one_test_policy_share,
    one_test_policy_write,
    parent_resource_id,
    resource_id1,
    resource_id2,
    resource_id3,
    resource_id7,
    resource_id9,
    resource_id10,
    user_id_nonexistent,
)

# region AccessPolicy CRUD tests


@pytest.mark.anyio
async def test_admin_creates_access_policy(
    register_current_user, register_one_resource
):
    """Test creating an access policy."""

    current_admin_user = await register_current_user(current_user_data_admin)

    policy = AccessPolicy.model_validate(one_test_policy_read)
    await register_one_resource(policy.resource_id, ProtectedResource)

    async with AccessPolicyCRUD() as policy_crud:
        await register_current_user(current_user_data_user1)
        created_policy = await policy_crud.create(policy, current_admin_user)

    modelled_test_policy = AccessPolicyCreate.model_validate(one_test_policy_read)
    assert int(created_policy.id)
    assert created_policy.identity_id == modelled_test_policy.identity_id
    assert created_policy.resource_id == modelled_test_policy.resource_id
    assert created_policy.action == modelled_test_policy.action


@pytest.mark.anyio
async def test_owner_creates_access_policy(
    register_current_user,
    add_one_test_access_policy,
):
    """Test creating an access policy."""

    # users need to be registered for the policies to be created:
    sharing_user = await register_current_user(current_user_data_user1)
    await register_current_user(current_user_data_user3)

    # Admin needs to register the first resource - owned by user 1:
    current_admin_user = await register_current_user(current_user_data_admin)
    await add_one_test_access_policy(one_test_policy_own, current_admin_user)

    # User 1 shares with user 3:
    async with AccessPolicyCRUD() as policy_crud:
        policy = AccessPolicy.model_validate(one_test_policy_share)
        created_policy = await policy_crud.create(policy, sharing_user)

    modelled_test_policy = AccessPolicyCreate.model_validate(one_test_policy_share)
    assert int(created_policy.id)
    assert created_policy.identity_id == modelled_test_policy.identity_id
    assert created_policy.resource_id == modelled_test_policy.resource_id
    assert created_policy.action == modelled_test_policy.action


@pytest.mark.anyio
async def test_reader_creates_access_policy_fails(
    register_current_user,
    add_one_test_access_policy,
):
    """Test creating an access policy."""

    # users need to be registered for the policies to be created:
    sharing_user = await register_current_user(current_user_data_user1)
    await register_current_user(current_user_data_user3)

    # # resources need to be registered for the policies to be created:
    # policy = AccessPolicy.model_validate(one_test_policy_share)

    # Admin needs to register the first resource - owned by user 1:
    current_admin_user = await register_current_user(current_user_data_admin)
    await add_one_test_access_policy(one_test_policy_read, current_admin_user)

    try:
        # User 1 (with read-only permissions) tries to share with user 3:
        async with AccessPolicyCRUD() as policy_crud:
            policy = AccessPolicy.model_validate(one_test_policy_share)
            await policy_crud.create(policy, sharing_user)
    except HTTPException as err:
        assert err.status_code == 403
        assert err.detail == "Forbidden."


@pytest.mark.anyio
async def test_writer_creates_access_policy_fails(
    register_current_user,
    add_one_test_access_policy,
):
    """Test creating an access policy."""

    # users need to be registered for the policies to be created:
    sharing_user = await register_current_user(current_user_data_user1)
    await register_current_user(current_user_data_user3)

    # # resources need to be registered for the policies to be created:
    # policy = AccessPolicy.model_validate(one_test_policy_share)

    # Admin needs to register the first resource - owned by user 1:
    current_admin_user = await register_current_user(current_user_data_admin)
    await add_one_test_access_policy(one_test_policy_write, current_admin_user)

    try:
        # User 1 (with read-only permissions) tries to share with user 3:
        async with AccessPolicyCRUD() as policy_crud:
            policy = AccessPolicy.model_validate(one_test_policy_share)
            await policy_crud.create(policy, sharing_user)
    except HTTPException as err:
        assert err.status_code == 403
        assert err.detail == "Forbidden."


@pytest.mark.anyio
async def test_create_access_policy_for_public_resource(
    register_current_user, register_many_resources
):
    """Test preventing the creation of a duplicate access policy."""

    current_admin_user = await register_current_user(current_user_data_admin)
    _ = register_many_resources
    modelled_policy = AccessPolicy.model_validate(one_test_policy_public_read)
    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.create(modelled_policy, current_admin_user)

    assert created_policy.resource_id == modelled_policy.resource_id
    assert created_policy.identity_id is None
    assert created_policy.action == modelled_policy.action


@pytest.mark.anyio
async def test_prevent_create_duplicate_public_access_policy_fails(
    register_current_user,
    register_many_resources,
):
    """Test preventing the creation of a duplicate public access policy."""

    current_admin_user = await register_current_user(current_user_data_admin)
    _ = register_many_resources
    read_policy = AccessPolicy.model_validate(one_test_policy_public_read)
    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.create(read_policy, current_admin_user)

    assert created_policy.resource_id == read_policy.resource_id
    assert created_policy.identity_id is None
    assert created_policy.action == read_policy.action
    async with AccessPolicyCRUD() as policy_crud:
        try:
            write_policy = AccessPolicy.model_validate(one_test_policy_public_write)
            policy = await policy_crud.create(write_policy, current_admin_user)
            print(policy)
        except HTTPException as err:
            assert err.status_code == 409
            assert (
                err.detail
                == "Access policy for identity and resource already exists. Update instead of create."
            )
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_prevent_deleting_public_leaves_all_other_access(
    register_current_user,
    register_many_current_users,
    register_many_resources,
):
    """Test preventing the deletion of a public access policy leaves all other access policies intact."""

    current_admin_user = await register_current_user(current_user_data_admin)
    _ = register_many_resources
    _ = register_many_current_users
    read_policy = AccessPolicy.model_validate(one_test_policy_public_read)
    user_owns_policy = AccessPolicy.model_validate(many_test_policies[0])
    async with AccessPolicyCRUD() as policy_crud:
        created_public_policy = await policy_crud.create(
            read_policy, current_admin_user
        )
        created_user_owns_policy = await policy_crud.create(
            user_owns_policy, current_admin_user
        )

    assert created_public_policy.resource_id == read_policy.resource_id
    assert created_public_policy.identity_id is None
    assert created_public_policy.action == read_policy.action
    assert created_public_policy.public is True

    assert created_user_owns_policy.resource_id == user_owns_policy.resource_id
    assert created_user_owns_policy.identity_id == user_owns_policy.identity_id
    assert created_user_owns_policy.action == user_owns_policy.action
    assert created_user_owns_policy.public is False

    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            current_admin_user,
            AccessPolicyDelete(
                resource_id=created_public_policy.resource_id,
                public=True,
            ),
        )
        remaining_policies = await policy_crud.read(
            resource_id=created_public_policy.resource_id,
            current_user=current_admin_user,
        )

    assert len(remaining_policies) == 1
    assert remaining_policies[0].resource_id == created_user_owns_policy.resource_id
    assert remaining_policies[0].identity_id == created_user_owns_policy.identity_id
    assert remaining_policies[0].action == created_user_owns_policy.action
    assert remaining_policies[0].public is False


@pytest.mark.anyio
async def test_create_access_policy_for_public_resource_with_identity_fails(
    register_current_user,
):
    """Test preventing the creation of a public access policy with specific identity."""

    current_admin_user = await register_current_user(current_user_data_admin)

    public_resource_policy_with_identity = {
        **one_test_policy_public_read,
        "identity_id": str(uuid.uuid4()),
    }
    # Intentionally bypass pydantic validation so the CRUD layer's authorization
    # check (not the model validator) is what rejects the policy.
    modelled_policy = AccessPolicy(**public_resource_policy_with_identity)  # type: ignore[arg-type]

    try:
        async with AccessPolicyCRUD() as policy_crud:
            await policy_crud.create(modelled_policy, current_admin_user)
    except Exception as err:
        assert err.status_code == 403  # type: ignore[attr-defined]
        assert err.detail == "Forbidden."  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_create_access_policy_for_non_public_resource_without_identity_fails(
    register_current_user,
):
    """Test preventing the creation of a public access policy with specific identity."""

    invalid_policy = {
        "resource_id": str(uuid.uuid4()),
        "action": "read",
    }

    current_admin_user = await register_current_user(current_user_data_admin)

    try:
        async with AccessPolicyCRUD() as policy_crud:
            await policy_crud.create(invalid_policy, current_admin_user)  # type: ignore[arg-type]
    except Exception as err:
        # TBD: change to 422?
        assert err.status_code == 403  # type: ignore[attr-defined]
        assert err.detail == "Forbidden."  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_create_access_policy_with_allow_override_without_current_user(
    register_many_resources,
):
    """Test creating a public access policy with allow_override=True and no current_user."""

    _ = register_many_resources
    modelled_policy = AccessPolicy.model_validate(one_test_policy_public_read)
    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.create(
            modelled_policy,
            current_user=None,  # No authentication
            allow_override=True,  # Bypass authorization
        )

    assert created_policy.resource_id == modelled_policy.resource_id
    assert created_policy.identity_id is None
    assert created_policy.action == modelled_policy.action
    assert created_policy.public is True


@pytest.mark.anyio
async def test_create_access_policy_without_current_user_fails(register_many_resources):
    """Test that creating access policy without current_user and without allow_override raises 401."""

    _ = register_many_resources
    modelled_policy = AccessPolicy.model_validate(one_test_policy_public_read)

    try:
        async with AccessPolicyCRUD() as policy_crud:
            await policy_crud.create(
                modelled_policy,
                current_user=None,  # No authentication
                allow_override=False,  # Don't bypass authorization
            )
    except Exception as err:
        assert err.status_code == 403  # type: ignore[attr-defined]
        assert err.detail == "Forbidden."  # type: ignore[attr-defined]
    else:
        pytest.fail("Expected HTTPException with 403 status code")


@pytest.mark.anyio
async def test_create_access_policy_with_allow_override_bypasses_authorization(
    register_current_user, register_many_resources
):
    """Test that allow_override=True bypasses all authorization checks."""

    # Register both users
    user1 = await register_current_user(current_user_data_user1)
    current_user = await register_current_user(current_user_data_user2)
    _ = register_many_resources
    # Try to create policy for resource user2 doesn't own, granting access to user1
    policy = AccessPolicyCreate(
        resource_id=uuid.UUID(resource_id1),  # User2 doesn't own this
        identity_id=user1.user_id,  # Grant access to user1
        action=Action.read,
    )

    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.create(
            policy,
            current_user=current_user,
            allow_override=True,  # Should bypass ownership check
        )

    assert created_policy.resource_id == uuid.UUID(resource_id1)
    assert created_policy.identity_id == user1.user_id
    assert created_policy.action == Action.read


@pytest.mark.anyio
async def test_create_access_policy_for_own_user_object(
    register_current_user, register_many_resources
):
    """Test that users can create access policy for their own user object without allow_override."""

    current_user = await register_current_user(current_user_data_user1)
    user2 = await register_current_user(current_user_data_user2)
    _ = register_many_resources
    # Create policy for own user_id (should be allowed by __always_allow)
    policy = AccessPolicyCreate(
        resource_id=current_user.user_id,
        identity_id=user2.user_id,  # Grant access to user2
        action=Action.read,
    )

    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.create(
            policy,
            current_user=current_user,
            allow_override=False,  # Should pass via __always_allow
        )

    assert created_policy.resource_id == current_user.user_id
    assert created_policy.identity_id == user2.user_id


@pytest.mark.anyio
async def test_create_non_public_policy_with_allow_override_without_current_user_fails(
    register_many_resources,
):
    """Test that creating non-public access policy with allow_override but no current_user raises 403."""

    _ = register_many_resources
    # Try to create a non-public policy without authentication
    non_public_policy = AccessPolicyCreate(
        resource_id=uuid.uuid4(),
        identity_id=uuid.uuid4(),
        action=Action.read,
        public=False,  # Non-public policy
    )

    try:
        async with AccessPolicyCRUD() as policy_crud:
            await policy_crud.create(
                non_public_policy,
                current_user=None,  # No authentication
                allow_override=True,  # Even with override, shouldn't allow non-public without auth
            )
    except HTTPException as err:
        assert err.status_code == 403
        assert err.detail == "Forbidden."
    else:
        pytest.fail(
            "Expected HTTPException with 403 status code - cannot create non-public policy without authentication"
        )


# TBD: implement tests for filters_allowed and allowed methods - or leave this to the read / delete?


@pytest.mark.anyio
async def test_admin_read_access_policy_by_resource(
    register_many_current_users,
    register_many_resources,
    add_many_test_access_policies,
):
    """Test reading an access policy for a given resource."""
    current_admin_user = register_many_current_users[0]
    _ = register_many_resources
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        # read_policy = await policy_crud.read_by_resource(
        read_policy = await policy_crud.read(
            resource_id=policies[1].resource_id,
            current_user=current_admin_user,
        )
        assert len(read_policy) == 2

        assert int(read_policy[0].id)
        assert read_policy[0].identity_id == policies[1].identity_id
        assert read_policy[0].resource_id == policies[1].resource_id
        assert read_policy[0].action == policies[1].action

        assert int(read_policy[1].id)
        assert read_policy[1].identity_id == policies[2].identity_id
        assert read_policy[1].resource_id == policies[2].resource_id
        assert read_policy[1].action == policies[2].action


@pytest.mark.anyio
async def test_user_read_access_policy_by_resource_id(
    register_many_current_users,
    register_many_resources,
    add_many_test_access_policies,
):
    """Test user reading an access policy by id."""

    _ = register_many_resources
    policies = add_many_test_access_policies
    current_user1 = register_many_current_users[1]

    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            resource_id=policies[1].resource_id, current_user=current_user1
        )

    assert int(read_policy[0].id)
    assert read_policy[0].identity_id == policies[1].identity_id
    assert read_policy[0].resource_id == policies[1].resource_id
    assert read_policy[0].action == policies[1].action


# TBD: change to resource_id / identity_id or delete?
@pytest.mark.anyio
async def test_read_access_policy_by_id_without_permission(
    register_many_current_users,
    register_many_resources,
    add_many_test_access_policies,
):
    """Test reading an access policy by id without permission."""
    _ = register_many_current_users
    _ = register_many_resources
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(resource_id=policies[2].resource_id)
        assert result == []


# TBD: implement tests for filters_allowed logic:
# - public resource


@pytest.mark.anyio
async def test_read_access_policy_for_nonexisting_resource_id(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy by id."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    _ = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            resource_id=uuid.uuid4(),
            current_user=current_admin_user,
        )
        assert result == []


@pytest.mark.anyio
async def test_read_access_policy_by_identity(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading multiple access policies for a given identity."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            identity_id=current_user_data_user2["user_id"],
            current_user=current_admin_user,
        )

    assert len(read_policy) == 2

    assert int(read_policy[0].id)
    assert read_policy[0].identity_id == policies[0].identity_id
    assert read_policy[0].resource_id == policies[0].resource_id
    assert read_policy[0].action == policies[0].action

    assert int(read_policy[1].id)
    assert read_policy[1].identity_id == policies[4].identity_id
    assert read_policy[1].resource_id == policies[4].resource_id
    assert read_policy[1].action == policies[4].action


@pytest.mark.anyio
async def test_read_access_policy_for_nonexisting_identity(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy for an identity, that does not exist."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    _ = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            identity_id=uuid.UUID(user_id_nonexistent),
            current_user=current_admin_user,
        )
        assert result == []


@pytest.mark.anyio
async def test_read_access_policy_by_resource_missing_resource_type(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy for a given resource."""
    _ = register_many_resources
    current_admin_user = register_many_current_users
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        try:
            # await policy_crud.read_by_resource(
            await policy_crud.read(
                resource_id=policies[1].resource_id,
                current_user=current_admin_user,
            )
        except Exception as err:
            assert err.status_code == 404  # type: ignore[attr-defined]
            assert err.detail == "Access policy not found."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_read_access_policy_for_wrong_resource_type(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy for a given resource."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            resource_id=policies[1].resource_id,
            resource_type="wrong_resource_type",  # type: ignore[arg-type]
            current_user=current_admin_user,
        )
        assert result == []


@pytest.mark.anyio
async def test_read_access_policy_by_identity_and_resource(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy by identity and resource."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        # read_policy = await policy_crud.read_by_identity_and_resource(
        read_policy = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            current_user=current_admin_user,
        )

    assert len(read_policy) == 1

    assert int(read_policy[0].id)
    assert read_policy[0].identity_id == policies[2].identity_id
    assert read_policy[0].resource_id == policies[2].resource_id
    assert read_policy[0].action == policies[2].action


@pytest.mark.anyio
async def test_read_access_policy_by_identity_and_resource_and_action(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test reading an access policy by identity and resource."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=policies[2].action,
            current_user=current_admin_user,
        )

    assert len(read_policy) == 1

    assert int(read_policy[0].id)
    assert read_policy[0].identity_id == policies[2].identity_id
    assert read_policy[0].resource_id == policies[2].resource_id
    assert read_policy[0].action == policies[2].action


@pytest.mark.anyio
async def test_admin_changes_access_policy_from_write_to_own(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test updating an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    update_policy = AccessPolicyUpdate(
        **policies[2].model_dump(), new_action=Action.own
    )
    async with AccessPolicyCRUD() as policy_crud:
        updated_policy = await policy_crud.update(
            access_policy=update_policy,
            current_user=current_admin_user,
        )

    assert int(updated_policy.id)
    assert int(updated_policy.id) == policies[2].id
    assert updated_policy.identity_id == policies[2].identity_id
    assert updated_policy.resource_id == policies[2].resource_id
    assert updated_policy.action == Action.own

    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=Action.write,
            current_user=current_admin_user,
        )
        assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=Action.own,
            current_user=current_admin_user,
        )

    assert updated_policy == read_policy[0]


@pytest.mark.anyio
async def test_owner_user_changes_access_policy_from_write_to_own(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test updating an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    update_policy = AccessPolicyUpdate(
        **policies[2].model_dump(), new_action=Action.own
    )
    async with AccessPolicyCRUD() as policy_crud:
        updated_policy = await policy_crud.update(
            access_policy=update_policy,
            current_user=CurrentUserData(**current_user_data_user1),
        )

    assert int(updated_policy.id)
    assert int(updated_policy.id) == policies[2].id
    assert updated_policy.identity_id == policies[2].identity_id
    assert updated_policy.resource_id == policies[2].resource_id
    assert updated_policy.action == Action.own

    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=Action.write,
            current_user=current_admin_user,
        )
        assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=Action.own,
            current_user=current_admin_user,
        )

    assert updated_policy == read_policy[0]


@pytest.mark.anyio
async def test_owner_user_creates_new_access_policy_through_update(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test updating an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    _ = add_many_test_access_policies
    create_policy = AccessPolicyUpdate(
        identity_id=uuid.UUID(identity_id_user2),
        resource_id=uuid.UUID(resource_id2),
        new_action=Action.write,
    )
    del create_policy.action
    async with AccessPolicyCRUD() as policy_crud:
        created_policy = await policy_crud.update(
            access_policy=create_policy,
            current_user=CurrentUserData(**current_user_data_user1),
        )

    assert int(created_policy.id)
    assert created_policy.identity_id == uuid.UUID(identity_id_user2)
    assert created_policy.resource_id == uuid.UUID(resource_id2)
    assert created_policy.action == Action.write

    async with AccessPolicyCRUD() as policy_crud:
        read_policy = await policy_crud.read(
            identity_id=uuid.UUID(identity_id_user2),
            resource_id=uuid.UUID(resource_id2),
            action=Action.write,
            current_user=current_admin_user,
        )

    assert created_policy == read_policy[0]


@pytest.mark.anyio
async def test_user_fails_to_create_new_access_policy_through_update_missing_access(
    register_many_resources,
    register_many_current_users,
):
    """Test updating an access policy."""
    _ = register_many_resources
    _ = register_many_current_users
    create_policy = AccessPolicyUpdate(
        identity_id=uuid.UUID(identity_id_user2),
        resource_id=uuid.UUID(resource_id2),
        new_action=Action.write,
    )
    del create_policy.action
    try:
        async with AccessPolicyCRUD() as policy_crud:
            await policy_crud.update(
                access_policy=create_policy,
                current_user=CurrentUserData(**current_user_data_user1),
            )
    except Exception as err:
        assert err.status_code == 404  # type: ignore[attr-defined]
        assert str(err.detail) == "Access policy not found."  # type: ignore[attr-defined]
    else:
        pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_non_owner_user_tries_to_change_access_policy_from_write_to_own(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test updating an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies
    update_policy = AccessPolicyUpdate(
        **policies[2].model_dump(), new_action=Action.own
    )
    async with AccessPolicyCRUD() as policy_crud:
        try:
            await policy_crud.update(
                access_policy=update_policy,
                current_user=CurrentUserData(**current_user_data_user2),
            )
        except Exception as err:
            assert err.status_code == 404  # type: ignore[attr-defined]
            assert err.detail == "Access policy not found."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")

    async with AccessPolicyCRUD() as policy_crud:
        old_policy_still_in_place = await policy_crud.read(
            identity_id=policies[2].identity_id,
            resource_id=policies[2].resource_id,
            action=Action.write,
            current_user=current_admin_user,
        )

    assert int(old_policy_still_in_place[0].id) == int(policies[2].id)
    assert old_policy_still_in_place[0].identity_id == policies[2].identity_id
    assert old_policy_still_in_place[0].resource_id == policies[2].resource_id
    assert old_policy_still_in_place[0].action == policies[2].action


@pytest.mark.anyio
async def test_admin_deletes_access_policy(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policy = policies[2]
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policy,
            current_user=current_admin_user,
        )

    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            resource_id=policies[2].resource_id,
            identity_id=policies[2].identity_id,
            action=policies[2].action,
            current_user=current_admin_user,
        )
        assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies) - 1


@pytest.mark.anyio
async def test_admin_deletes_all_access_policies_for_a_resource(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policies = AccessPolicyDelete(resource_id=uuid.UUID(resource_id1))
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policies,
            current_user=current_admin_user,
        )

    expected_deletion = [
        policies[0],
        policies[5],
        policies[9],
    ]
    async with AccessPolicyCRUD() as policy_crud:
        for policy in expected_deletion:
            result = await policy_crud.read(
                resource_id=policy.resource_id,
                identity_id=policy.identity_id,
                action=policy.action,
                current_user=current_admin_user,
            )
            assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == 7

    assert all_policies_after_deletion[0] == policies[1]
    assert all_policies_after_deletion[1] == policies[2]
    assert all_policies_after_deletion[2] == policies[3]
    assert all_policies_after_deletion[3] == policies[4]
    assert all_policies_after_deletion[4] == policies[6]
    assert all_policies_after_deletion[5] == policies[7]
    assert all_policies_after_deletion[6] == policies[8]


@pytest.mark.anyio
async def test_admin_deletes_all_access_policies_for_an_identity(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policies = AccessPolicyDelete(identity_id=uuid.UUID(identity_id_user1))
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policies,
            current_user=current_admin_user,
        )

    expected_deletion = [
        policies[1],
        policies[5],
        policies[6],
        policies[7],
    ]
    async with AccessPolicyCRUD() as policy_crud:
        for policy in expected_deletion:
            result = await policy_crud.read(
                resource_id=policy.resource_id,
                identity_id=policy.identity_id,
                action=policy.action,
                current_user=current_admin_user,
            )
            assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == 6

    assert all_policies_after_deletion[0] == policies[0]
    assert all_policies_after_deletion[1] == policies[2]
    assert all_policies_after_deletion[2] == policies[3]
    assert all_policies_after_deletion[3] == policies[4]
    assert all_policies_after_deletion[4] == policies[8]
    assert all_policies_after_deletion[5] == policies[9]


@pytest.mark.anyio
async def test_user_deletes_all_access_policies_for_a_resource_with_owner_rights(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policies = AccessPolicyDelete(resource_id=uuid.UUID(resource_id1))
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policies,
            current_user=CurrentUserData(**current_user_data_user2),
        )

    expected_deletion = [
        policies[0],
        policies[5],
        policies[9],
    ]
    async with AccessPolicyCRUD() as policy_crud:
        for policy in expected_deletion:
            result = await policy_crud.read(
                resource_id=policy.resource_id,
                identity_id=policy.identity_id,
                action=policy.action,
                current_user=current_admin_user,
            )
            assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == 7

    assert all_policies_after_deletion[0] == policies[1]
    assert all_policies_after_deletion[1] == policies[2]
    assert all_policies_after_deletion[2] == policies[3]
    assert all_policies_after_deletion[3] == policies[4]
    assert all_policies_after_deletion[4] == policies[6]
    assert all_policies_after_deletion[5] == policies[7]
    assert all_policies_after_deletion[6] == policies[8]


@pytest.mark.anyio
async def test_admin_tries_to_delete_all_public_access_policies(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    async with AccessPolicyCRUD() as policy_crud:
        try:
            delete_policies = AccessPolicyDelete(public=True)
            await policy_crud.delete(
                access_policy=delete_policies,
                current_user=current_admin_user,
            )
        except Exception as err:
            assert (
                "Value error, Only one public resource can be deleted at a time."
                in str(err)
            )
        else:
            pytest.fail("No Value error raised!")

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


@pytest.mark.anyio
async def test_admin_tries_to_delete_all_own_access_policies(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    async with AccessPolicyCRUD() as policy_crud:
        try:
            delete_policies = AccessPolicyDelete(action=Action.own)
            await policy_crud.delete(
                access_policy=delete_policies,
                current_user=current_admin_user,
            )
        except Exception as err:
            assert (
                "Either resource_id or identity_id required when deleting policies."
                in str(err)
            )
        else:
            pytest.fail("No Value error raised!")

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


@pytest.mark.anyio
async def test_admin_tries_to_delete_all_write_access_policies(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    async with AccessPolicyCRUD() as policy_crud:
        try:
            delete_policies = AccessPolicyDelete(action=Action.write)
            await policy_crud.delete(
                access_policy=delete_policies,
                current_user=current_admin_user,
            )
        except Exception as err:
            assert (
                "Either resource_id or identity_id required when deleting policies."
                in str(err)
            )
        else:
            pytest.fail("No Value error raised!")

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


@pytest.mark.anyio
async def test_admin_tries_to_delete_all_read_access_policies(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    async with AccessPolicyCRUD() as policy_crud:
        try:
            delete_policies = AccessPolicyDelete(action=Action.read)
            await policy_crud.delete(
                access_policy=delete_policies,
                current_user=current_admin_user,
            )
        except Exception as err:
            assert (
                "Either resource_id or identity_id required when deleting policies."
                in str(err)
            )
        else:
            pytest.fail("No Value error raised!")

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


@pytest.mark.anyio
async def test_user_deletes_all_access_policies_for_a_resource_without_owner_rights(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policies = AccessPolicyDelete(resource_id=uuid.UUID(resource_id2))
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policies,
            current_user=CurrentUserData(**current_user_data_user3),
        )

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


@pytest.mark.anyio
async def test_user_deletes_access_policy_with_owner_rights(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policy = policies[2]  # write access for user3 to resource2
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policy,
            current_user=CurrentUserData(
                **current_user_data_user1
            ),  # policy2 gives user1 own access to resource2
        )

    async with AccessPolicyCRUD() as policy_crud:
        result = await policy_crud.read(
            resource_id=policies[2].resource_id,
            identity_id=policies[2].identity_id,
            action=policies[2].action,
            current_user=current_admin_user,
        )
        assert result == []

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies) - 1


@pytest.mark.anyio
async def test_user_deletes_access_policy_without_owner_rights(
    register_many_resources,
    register_many_current_users,
    add_many_test_access_policies,
):
    """Test deleting an access policy."""
    _ = register_many_resources
    current_admin_user = register_many_current_users[0]
    policies = add_many_test_access_policies

    async with AccessPolicyCRUD() as policy_crud:
        all_policies_before_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_before_deletion) == len(policies)

    delete_policy = policies[2]  # write access for user3 to resource2
    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.delete(
            access_policy=delete_policy,
            current_user=CurrentUserData(
                **current_user_data_user2
            ),  # no policy gives user2 own access to resource2
        )

    # read the specific policy to check if it still exists
    async with AccessPolicyCRUD() as policy_crud:
        policy2_still_exists = await policy_crud.read(
            resource_id=policies[2].resource_id,
            identity_id=policies[2].identity_id,
            action=policies[2].action,
            current_user=current_admin_user,
        )
        assert policy2_still_exists[0] == policies[2]

    # read all policies to check if the number of policies is still the same
    async with AccessPolicyCRUD() as policy_crud:
        all_policies_after_deletion = await policy_crud.read(
            current_user=current_admin_user
        )

    assert len(all_policies_after_deletion) == len(policies)


# endregion AccessPolicy CRUD tests

# region AccessLogging CRUD tests


@pytest.mark.anyio
async def test_create_access_log(register_many_current_users, register_many_resources):
    """Test creating an access log."""
    current_user = register_many_current_users[1]
    resource2_id = register_many_resources[1]
    access_log = AccessLogCreate(
        identity_id=current_user.user_id,
        resource_id=resource2_id,
        action=Action.read,
        status_code=200,
    )

    async with AccessLoggingCRUD() as logging_crud:
        created_log = await logging_crud.create(access_log)

    assert created_log.id is not None
    assert created_log.identity_id == access_log.identity_id
    assert created_log.resource_id == access_log.resource_id
    assert created_log.action == access_log.action
    assert created_log.status_code == access_log.status_code


@pytest.mark.anyio
async def test_create_many_access_logs_commits_once():
    """Test creating multiple access logs in one transaction."""
    session = Mock(spec=AsyncSession)
    session.info = {}
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    access_logs = [
        AccessLogCreate(
            identity_id=uuid.uuid4(),
            resource_id=uuid.uuid4(),
            action=Action.read,
            status_code=200,
        )
        for _ in range(3)
    ]

    created_logs = await AccessLoggingCRUD(session=session).create_many(access_logs)

    assert len(created_logs) == len(access_logs)
    session.add_all.assert_called_once_with(created_logs)
    session.commit.assert_awaited_once_with()
    session.rollback.assert_not_awaited()


@pytest.mark.anyio
async def test_create_many_access_logs_with_empty_batch_skips_session():
    """Test that an empty access-log batch does not open a transaction."""
    session = Mock(spec=AsyncSession)
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    created_logs = await AccessLoggingCRUD(session=session).create_many([])

    assert created_logs == []
    session.add_all.assert_not_called()
    session.commit.assert_not_awaited()
    session.rollback.assert_not_awaited()


@pytest.mark.anyio
async def test_read_entity_metadata_maps_grouped_dates():
    """Test mapping one grouped query to metadata by resource ID."""
    session = Mock(spec=AsyncSession)
    response = Mock()
    resource_id = uuid.uuid4()
    creation_date = datetime(2026, 9, 1, 10, 0)
    last_modified_date = datetime(2026, 9, 2, 11, 0)
    response.all.return_value = [(resource_id, creation_date, last_modified_date)]
    session.exec = AsyncMock(return_value=response)

    metadata = await AccessLoggingCRUD(session=session).read_entity_metadata(
        [resource_id]
    )

    assert metadata == {
        resource_id: {
            "creation_date": creation_date,
            "last_modified_date": last_modified_date,
        }
    }
    session.exec.assert_awaited_once()


@pytest.mark.anyio
async def test_read_entity_metadata_with_empty_ids_skips_query():
    """Test that empty metadata reads do not query the database."""
    session = Mock(spec=AsyncSession)
    session.exec = AsyncMock()

    metadata = await AccessLoggingCRUD(session=session).read_entity_metadata([])

    assert metadata == {}
    session.exec.assert_not_awaited()


@pytest.mark.anyio
async def test_read_cursor_returns_latest_log_id():
    """Test reading the monotonic access-log cursor."""
    session = Mock(spec=AsyncSession)
    response = Mock()
    response.one.return_value = 42
    session.exec = AsyncMock(return_value=response)

    cursor = await AccessLoggingCRUD(session=session).read_cursor()

    assert cursor == 42
    session.exec.assert_awaited_once()


@pytest.mark.anyio
async def test_read_entity_mutations_after_returns_latest_mutation_per_entity():
    """Test mutation classification and latest-event compaction."""
    session = Mock(spec=AsyncSession)
    response = Mock()
    created_then_updated_id = uuid.uuid4()
    deleted_id = uuid.uuid4()
    response.all.return_value = [
        (11, created_then_updated_id, Action.own, 201),
        (12, deleted_id, Action.own, 200),
        (13, created_then_updated_id, Action.write, 200),
    ]
    session.exec = AsyncMock(return_value=response)

    mutations = await AccessLoggingCRUD(session=session).read_entity_mutations_after(
        cursor=10,
        entity_type=ResourceType.demo_resource,
    )

    assert mutations == [
        {"cursor": 12, "entity_id": deleted_id, "kind": "deleted"},
        {
            "cursor": 13,
            "entity_id": created_then_updated_id,
            "kind": "updated",
        },
    ]
    session.exec.assert_awaited_once()


@pytest.mark.anyio
async def test_read_access_rights_uses_highest_allowed_action():
    """Test that action checks stop after the highest matching permission."""
    session = Mock(spec=AsyncSession)
    own_response = Mock()
    own_response.all.return_value = []
    write_response = Mock()
    resource_id = uuid.uuid4()
    write_response.all.return_value = [resource_id]
    session.exec = AsyncMock(side_effect=[own_response, write_response])
    crud = AccessPolicyCRUD(session=session)
    crud.filters_allowed = Mock(side_effect=lambda statement, **_kwargs: statement)

    access_rights = await crud.read_access_rights(
        entity_ids=[resource_id],
        model=ProtectedResource,
        current_user=CurrentUserData.model_validate(current_user_data_user1),
    )

    assert access_rights == {resource_id: Action.write}
    assert session.exec.await_count == 2
    assert crud.filters_allowed.call_args_list[0].kwargs["action"] == Action.own
    assert crud.filters_allowed.call_args_list[1].kwargs["action"] == Action.write


# TBD: check if the rest is covered through test_access.py!

# endregion AccessLogging CRUD tests

# region ResourceHierarchy CRUD tests


@pytest.fixture(
    params=[
        (ResourceHierarchyCRUD, ProtectedResource, ResourceType.protected_resource),
        (IdentityHierarchyCRUD, Group, IdentityType.group),
    ],
    ids=["resource", "identity"],
)
async def recursive_hierarchy_graph(
    request,
    monkeypatch,
    register_current_user,
    register_one_resource,
    add_one_test_access_policy,
    get_async_test_session,
):
    crud_type, model, entity_type = request.param
    hierarchy = (
        ResourceHierarchy if crud_type is ResourceHierarchyCRUD else IdentityHierarchy
    )
    # Exercise recursive structures without changing the production type allowlists.
    monkeypatch.setitem(hierarchy.relations, entity_type, [entity_type])
    current_user = await register_current_user(current_user_data_user1)
    await register_current_user(current_user_data_admin)
    node_ids = [uuid.uuid4() for _ in range(4)]
    for index, node_id in enumerate(node_ids):
        await register_one_resource(node_id, model)
        if index in (0, 3):
            await add_one_test_access_policy(
                {
                    "resource_id": str(node_id),
                    "identity_id": str(current_user.user_id),
                    "action": Action.own,
                },
                model=model,
            )
    return crud_type, current_user, node_ids, get_async_test_session


@pytest.mark.anyio
@pytest.mark.parametrize(
    "edges, inherit",
    [
        ([(0, 1), (1, 2), (2, 3)], False),
        ([(0, 1), (1, 2), (2, 3)], True),
        ([(0, 1), (1, 2), (2, 1), (2, 3)], False),
    ],
    ids=["non-inheriting-path", "inheriting-path", "pre-existing-cycle"],
)
async def test_hierarchy_rejects_indirect_cycles(
    recursive_hierarchy_graph, edges, inherit
):
    crud_type, current_user, node_ids, session = recursive_hierarchy_graph
    async with crud_type(session=session) as crud:
        session.add_all(
            [
                crud.model(
                    parent_id=node_ids[parent],
                    child_id=node_ids[child],
                    inherit=inherit,
                )
                for parent, child in edges
            ]
        )
        await session.commit()
        await session.exec(text("SET LOCAL statement_timeout = '2s'"))

        with pytest.raises(HTTPException) as error:
            await crud.create(current_user, node_ids[3], node_ids[0])

        assert error.value.status_code == 409
        assert error.value.detail == "Hierarchy cycle detected."
        assert await session.get(crud.model, (node_ids[3], node_ids[0])) is None


@pytest.mark.anyio
async def test_hierarchy_traversal_terminates_with_unrelated_stored_cycle(
    recursive_hierarchy_graph,
):
    crud_type, current_user, node_ids, session = recursive_hierarchy_graph
    async with crud_type(session=session) as crud:
        session.add_all(
            [
                crud.model(parent_id=node_ids[parent], child_id=node_ids[child])
                for parent, child in [(0, 1), (1, 2), (2, 1)]
            ]
        )
        await session.commit()
        await session.exec(text("SET LOCAL statement_timeout = '2s'"))

        relation = await crud.create(current_user, node_ids[3], node_ids[0])

        assert relation.parent_id == node_ids[3]
        assert relation.child_id == node_ids[0]


@pytest.mark.anyio
async def test_hierarchy_rejects_self_links_after_type_checks(
    recursive_hierarchy_graph,
):
    crud_type, current_user, node_ids, session = recursive_hierarchy_graph
    async with crud_type(session=session) as crud:
        with pytest.raises(HTTPException) as error:
            await crud.create(current_user, node_ids[0], node_ids[0])

        assert error.value.status_code == 409
        assert error.value.detail == "Hierarchy cycle detected."


@pytest.mark.anyio
async def test_hierarchy_allows_diamond_and_shortcut(recursive_hierarchy_graph):
    crud_type, _, node_ids, session = recursive_hierarchy_graph
    current_user = CurrentUserData.model_validate(current_user_data_admin)
    async with crud_type(session=session) as crud:
        edges = [(0, 1), (0, 2), (1, 3), (2, 3), (0, 3)]
        for parent, child in edges:
            await crud.create(current_user, node_ids[parent], node_ids[child])

        assert len((await session.exec(select(crud.model))).all()) == len(edges)


@pytest.mark.anyio
async def test_hierarchy_checks_authorization_before_cycles(recursive_hierarchy_graph):
    crud_type, current_user, node_ids, session = recursive_hierarchy_graph
    async with crud_type(session=session) as crud:
        session.add(crud.model(parent_id=node_ids[0], child_id=node_ids[1]))
        await session.commit()

        with pytest.raises(HTTPException) as error:
            await crud.create(current_user, node_ids[1], node_ids[0])

        assert error.value.status_code == 403
        assert error.value.detail == "Forbidden."


@pytest.mark.anyio
async def test_concurrent_disjoint_links_cannot_collectively_create_cycle(
    recursive_hierarchy_graph, monkeypatch
):
    crud_type, _, node_ids, session = recursive_hierarchy_graph
    current_user = CurrentUserData.model_validate(current_user_data_admin)
    async with crud_type(session=session) as crud:
        for parent, child in [(0, 1), (2, 3)]:
            await crud.create(current_user, node_ids[parent], node_ids[child])
        hierarchy_model = crud.model
    first_checked, release = asyncio.Event(), asyncio.Event()
    original = crud_type._check_cycle
    checks = []

    async def hold_first_check(self, parent_id, child_id):
        await original(self, parent_id, child_id)
        checks.append((parent_id, child_id))
        if parent_id == node_ids[1]:
            first_checked.set()
            await release.wait()

    monkeypatch.setattr(crud_type, "_check_cycle", hold_first_check)
    async with crud_type() as first, crud_type() as second:
        first_task = asyncio.create_task(
            first.create(current_user, node_ids[1], node_ids[2])
        )
        second_task = None
        try:
            await asyncio.wait_for(first_checked.wait(), timeout=2)
            second_task = asyncio.create_task(
                second.create(current_user, node_ids[3], node_ids[0])
            )
            await asyncio.sleep(0.05)
            assert not second_task.done()
            assert len(checks) == 1
        finally:
            release.set()
            await first_task
        with pytest.raises(HTTPException) as error:
            await second_task
        assert error.value.status_code == 409
    assert await session.get(hierarchy_model, (node_ids[3], node_ids[0])) is None


@pytest.mark.anyio
async def test_hierarchy_lock_releases_after_cancellation_and_does_not_block_reads(
    get_async_test_session,
):
    acquired = asyncio.Event()

    async def hold():
        async with await get_async_session() as session:
            async with hierarchy_transaction(session, ResourceHierarchy):
                acquired.set()
                await asyncio.Event().wait()

    task = asyncio.create_task(hold())
    try:
        await asyncio.wait_for(acquired.wait(), timeout=2)
        async with hierarchy_transaction(get_async_test_session, IdentityHierarchy):
            await asyncio.wait_for(
                get_async_test_session.exec(select(ResourceHierarchy)), timeout=1
            )
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        async with hierarchy_transaction(get_async_test_session, ResourceHierarchy):
            pass
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.anyio
async def test_hierarchy_lock_wait_timeout_is_explicit_and_rolls_back(
    get_async_test_session,
):
    async with await get_async_session() as blocker:
        async with hierarchy_transaction(blocker, ResourceHierarchy):
            with pytest.raises(HTTPException) as error:
                async with hierarchy_transaction(
                    get_async_test_session, ResourceHierarchy
                ):
                    pytest.fail("A conflicting hierarchy lock must wait.")
            assert error.value.status_code == 503
            assert not get_async_test_session.in_transaction()
    async with hierarchy_transaction(get_async_test_session, ResourceHierarchy):
        pass


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy(
    register_many_resources,
    register_one_protected_child,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_admin_user,
            parent_id=resources[0],
            child_id=new_child_id,
        )

    assert created_hierarchy.parent_id == uuid.UUID(resources[0])
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is False
    assert created_hierarchy.order == 1  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_twice_fails(
    register_many_resources,
    register_one_protected_child,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_admin_user,
            parent_id=resources[0],
            child_id=new_child_id,
        )

    assert created_hierarchy.parent_id == uuid.UUID(resources[0])
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is False
    assert created_hierarchy.order == 1  # type: ignore[attr-defined]

    try:
        async with ResourceHierarchyCRUD() as hierarchy_crud:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=resources[0],
                child_id=new_child_id,
            )

    except HTTPException as err:
        assert err.status_code == 403
        assert err.detail == "Forbidden."


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_with_inheritance(
    register_many_resources,
    register_one_protected_child,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_admin_user,
            parent_id=resources[0],
            child_id=new_child_id,
            inherit=True,
        )

    assert created_hierarchy.parent_id == uuid.UUID(resources[0])
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is True
    assert created_hierarchy.order == 1  # type: ignore[attr-defined]


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_with_not_allowed_child_type(
    register_many_resources,
    register_one_resource,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources
    new_child_id = uuid.uuid4()
    await register_one_resource(resource_id=new_child_id, model=DemoResource)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=resources[0],
                child_id=new_child_id,
            )
        except HTTPException as err:
            assert err.status_code == 403
            assert err.detail == "Forbidden."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_parent_is_child_to_itself(
    register_many_resources,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=resources[0],
                child_id=resources[0],
            )
        except HTTPException as err:
            assert err.status_code == 403
            assert err.detail == "Forbidden."


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_with_nonexisting_parent(
    register_many_resources,
    register_one_protected_child,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    _ = register_many_resources
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=uuid.uuid4(),
                child_id=new_child_id,
            )
        except HTTPException as err:
            assert err.status_code == 403
            assert err.detail == "Forbidden."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_create_resource_hierarchy_with_nonexisting_child(
    register_many_resources,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    resources = register_many_resources
    new_child_id = uuid.uuid4()

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=resources[0],
                child_id=new_child_id,
            )
        except HTTPException as err:
            assert err.status_code == 403
            assert err.detail == "Forbidden."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_create_resource_hierarchy(
    register_current_user, add_one_test_access_policy, register_one_protected_child
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    # access_policies = add_many_test_access_policies

    await add_one_test_access_policy(
        {
            "identity_id": current_user_data.user_id,
            "resource_id": str(resource_id2),
            "action": Action.connect,
        }
    )

    new_child_id = register_one_protected_child

    await add_one_test_access_policy(
        {
            "identity_id": current_user_data.user_id,
            "resource_id": str(new_child_id),
            "action": Action.own,
        }
    )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_user_data,
            parent_id=uuid.UUID(resource_id2),
            child_id=new_child_id,
        )

    assert created_hierarchy.parent_id == uuid.UUID(resource_id2)
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is False


@pytest.mark.anyio
async def test_user_create_resource_hierarchy_without_access(
    register_current_user, add_many_test_access_policies, register_one_protected_child
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_user_data,
                parent_id=uuid.UUID(resource_id3),
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_create_resource_hierarchy_without_access_to_child(
    register_current_user, add_many_test_access_policies, register_one_protected_child
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    _ = add_many_test_access_policies
    new_child_id = register_one_protected_child

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_user_data,
                parent_id=uuid.UUID(resource_id3),
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_reads_resource_hierarchy_single_child_of_a_parent(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)
    new_child_id = register_one_protected_child

    relationship = await add_one_parent_child_resource_relationship(new_child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user,
            parent_id=relationship.parent_id,
        )

    assert len(read_relation) == 1
    assert read_relation[0].child_id == new_child_id
    assert read_relation[0].parent_id == relationship.parent_id
    assert read_relation[0].inherit == relationship.inherit
    assert "order" not in read_relation[0]  # type: ignore[operator]


@pytest.mark.anyio
async def test_admin_reads_resource_hierarchy_multiple_children_of_a_parent(
    add_many_parent_child_resource_relationships,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user, parent_id=uuid.UUID(parent_resource_id)
        )

    assert len(read_relation) == 10
    for relation, expected in zip(read_relation, many_test_child_resource_entities):
        assert relation.parent_id == uuid.UUID(parent_resource_id)
        assert relation.child_id == uuid.UUID(expected["id"])
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_allowed_children_of_a_parent(
    add_many_parent_child_resource_relationships,
    register_current_user,
    add_many_test_access_policies,
    add_one_test_access_policy,
):
    """Test reading all children of a parent resource."""
    current_user_data = await register_current_user(current_user_data_user3)

    await add_one_test_access_policy(
        {
            "identity_id": current_user_data.user_id,
            "resource_id": str(parent_resource_id),
            "action": Action.read,
        }
    )

    access_to_children_ids = [
        child_resource_id1,
        child_resource_id2,
        child_resource_id4,
        child_resource_id7,
        child_resource_id8,
        child_resource_id10,
    ]
    for child_id in access_to_children_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user_data.user_id,
                "resource_id": child_id,
                "action": Action.read,
            }
        )

    # async with AccessPolicyCRUD() as policy_crud:
    #     policies = await policy_crud.read(
    #         current_user=CurrentUserData(**current_user_data_admin),
    #         # current_user=current_user,
    #     )
    #     print("=== policies ===")
    #     pprint(policies)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_user_data, parent_id=uuid.UUID(parent_resource_id)
        )

    assert len(read_relation) == 6
    for relation, expected_child_id in zip(read_relation, access_to_children_ids):
        assert relation.parent_id == uuid.UUID(parent_resource_id)
        assert relation.child_id == uuid.UUID(expected_child_id)
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_children_of_a_parent_without_parent_access(
    add_many_parent_child_resource_relationships,
    register_current_user,
    add_many_test_access_policies,
    add_one_test_access_policy,
):
    """Test reading all children of a parent resource."""
    current_user_data = await register_current_user(current_user_data_user2)

    access_to_children_ids = [
        child_resource_id1,
        child_resource_id2,
        child_resource_id4,
        child_resource_id7,
        child_resource_id8,
        child_resource_id10,
    ]
    for child_id in access_to_children_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user_data.user_id,
                "resource_id": child_id,
                "action": Action.read,
            }
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user_data, parent_id=uuid.UUID(resource_id3)
        )
        assert result == []


@pytest.mark.anyio
async def test_admin_reads_resource_hierarchy_all_relationships(
    add_many_parent_child_resource_relationships,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.read(current_user=current_admin_user)
        except Exception as err:
            assert err.status_code == 404  # type: ignore[attr-defined]
            assert err.detail == "Hierarchy not found."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_reads_resource_hierarchy_single_parent_of_child(
    add_one_parent_child_resource_relationship,
    register_one_protected_child,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user,
            child_id=relationship.child_id,
        )

    assert len(read_relation) == 1
    assert read_relation[0].child_id == child_id
    assert read_relation[0].parent_id == relationship.parent_id
    assert read_relation[0].inherit == relationship.inherit
    assert "order" not in read_relation[0]  # type: ignore[operator]


@pytest.mark.anyio
async def test_admin_reads_resource_hierarchy_multiple_parents_of_a_child(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    for parent in many_resource_ids:
        await add_one_parent_child_resource_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user, child_id=child_id
        )

    assert len(read_relation) == 10
    for relation, expected_parent_id in zip(read_relation, many_resource_ids):
        assert relation.parent_id == uuid.UUID(expected_parent_id)
        assert relation.child_id == child_id
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_allowed_parents_of_a_child(
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = register_one_protected_child
    access_to_parent_ids = [
        resource_id3,
        resource_id7,
        resource_id9,
        resource_id10,
    ]

    for parent_id in access_to_parent_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": parent_id,
                "action": Action.read,
            },
        )

    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.read,
        },
    )
    for parent in many_resource_ids:
        await add_one_parent_child_resource_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_user, child_id=child_id
        )

    assert len(read_relation) == 4
    for relation, expected_parent_id in zip(read_relation, access_to_parent_ids):
        assert relation.parent_id == uuid.UUID(expected_parent_id)
        assert relation.child_id == child_id
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_allowed_parents_without_access_to_child(
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = register_one_protected_child
    access_to_parent_ids = [
        resource_id3,
        resource_id7,
        resource_id9,
        resource_id10,
    ]

    for parent_id in access_to_parent_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": parent_id,
                "action": Action.read,
            },
        )
    for parent in many_resource_ids:
        await add_one_parent_child_resource_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(current_user=current_user, child_id=child_id)
        assert result == []


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_allowed_parents_without_access_to_parents(
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = register_one_protected_child

    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.read,
        },
    )
    for parent in many_resource_ids:
        await add_one_parent_child_resource_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(current_user=current_user, child_id=child_id)
        assert result == []


@pytest.mark.anyio
async def test_user_reads_resource_hierarchy_all_parents_of_a_child_without_access(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test reading all children of a parent resource."""
    current_user_data = await register_current_user(current_user_data_user2)
    child_id = register_one_protected_child
    for parent in many_resource_ids:
        await add_one_parent_child_resource_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user_data, child_id=child_id
        )
        assert result == []


@pytest.mark.anyio
async def test_admin_updates_resource_hierarchy_to_add_inheritance(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy to add inheritance."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        updated_hierarchy = await hierarchy_crud.update(
            current_user=current_admin_user,
            hierarchy=BaseHierarchyUpdate(
                parent_id=relationship.parent_id,
                child_id=relationship.child_id,
                inherit=True,
            ),
        )

    assert updated_hierarchy.parent_id == relationship.parent_id
    assert updated_hierarchy.child_id == relationship.child_id
    assert updated_hierarchy.inherit is True


@pytest.mark.anyio
async def test_admin_updates_resource_hierarchy_to_remove_inheritance(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy to remove inheritance."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(
        child_id, inherit=True
    )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        updated_hierarchy = await hierarchy_crud.update(
            current_user=current_admin_user,
            hierarchy=BaseHierarchyUpdate(
                parent_id=relationship.parent_id,
                child_id=relationship.child_id,
                inherit=False,
            ),
        )

    assert updated_hierarchy.parent_id == relationship.parent_id
    assert updated_hierarchy.child_id == relationship.child_id
    assert updated_hierarchy.inherit is False


@pytest.mark.anyio
async def test_admin_updates_resource_hierarchy_with_nonexisting_relationship_fails(
    register_current_user,
):
    """Test updating a non-existing resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = uuid.uuid4()
    parent_id = uuid.uuid4()

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_admin_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=parent_id, child_id=child_id, inherit=True
                ),
            )
        except HTTPException as err:
            assert err.status_code == 404
            assert err.detail == "Hierarchy not found."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_updates_order_in_resource_hierarchy_is_ignored(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating the order in a resource hierarchy is ignored."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_admin_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=relationship.parent_id,
                    child_id=relationship.child_id,
                    inherit=True,
                ),
                order=2,  # type: ignore[unexpected-keyword-arg]
            )
        except TypeError as err:
            assert (
                "BaseHierarchyCRUD.update() got an unexpected keyword argument 'order'"
                in str(err)
            )
        else:
            pytest.fail("No Type Error raised!")


@pytest.mark.anyio
async def test_hierarchy_update_model_rejects_order():
    with pytest.raises(ValidationError):
        BaseHierarchyUpdate.model_validate(
            {"parent_id": uuid.uuid4(), "child_id": uuid.uuid4(), "order": 2}
        )


@pytest.mark.anyio
@pytest.mark.parametrize("label", ["", "Invalid", "two words", "under_score"])
async def test_hierarchy_update_model_rejects_invalid_labels(label):
    with pytest.raises(ValidationError):
        BaseHierarchyUpdate.model_validate(
            {"parent_id": uuid.uuid4(), "child_id": uuid.uuid4(), "label": label}
        )


@pytest.mark.anyio
@pytest.mark.parametrize("missing", ["parent_id", "child_id"])
async def test_hierarchy_update_model_requires_both_identifiers(missing):
    identifiers = {"parent_id": uuid.uuid4(), "child_id": uuid.uuid4()}
    del identifiers[missing]
    with pytest.raises(ValidationError) as error:
        BaseHierarchyUpdate.model_validate(identifiers)
    assert error.value.errors()[0]["loc"] == (missing,)


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_to_add_inheritance(
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy to successfully add inheritance."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.write,
        },
    )
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(many_resource_ids[0]),
            "action": Action.write,
        },
    )
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        updated_hierarchy = await hierarchy_crud.update(
            current_user=current_user,
            hierarchy=BaseHierarchyUpdate(
                parent_id=relationship.parent_id,
                child_id=relationship.child_id,
                inherit=True,
            ),
        )

    assert updated_hierarchy.parent_id == relationship.parent_id
    assert updated_hierarchy.child_id == relationship.child_id
    assert updated_hierarchy.inherit is True


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_to_remove_inheritance(
    add_one_test_access_policy,
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy to successfully remove inheritance."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.write,
        },
    )
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(many_resource_ids[0]),
            "action": Action.write,
        },
    )
    relationship = await add_one_parent_child_resource_relationship(
        child_id, inherit=True
    )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        updated_hierarchy = await hierarchy_crud.update(
            current_user=current_user,
            hierarchy=BaseHierarchyUpdate(
                parent_id=relationship.parent_id,
                child_id=relationship.child_id,
                inherit=False,
            ),
        )

    assert updated_hierarchy.parent_id == relationship.parent_id
    assert updated_hierarchy.child_id == relationship.child_id
    assert updated_hierarchy.inherit is False


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_without_access_to_child_fails(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy without access to child."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=relationship.parent_id,
                    child_id=relationship.child_id,
                    inherit=True,
                ),
            )
        except HTTPException as err:
            assert err.status_code == 404
            assert err.detail == "Hierarchy not found."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_without_access_to_parent_fails(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy without access to parent."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=relationship.parent_id,
                    child_id=relationship.child_id,
                    inherit=True,
                ),
            )
        except HTTPException as err:
            assert err.status_code == 404
            assert err.detail == "Hierarchy not found."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_with_read_only_access_to_child_fails(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy without access to child."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=relationship.parent_id,
                    child_id=relationship.child_id,
                    inherit=True,
                ),
            )
        except HTTPException as err:
            assert err.status_code == 404
            assert err.detail == "Hierarchy not found."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_updates_resource_hierarchy_with_read_only_access_to_parent_fails(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test updating a resource hierarchy without access to parent."""
    current_user = await register_current_user(current_user_data_user1)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.update(
                current_user=current_user,
                hierarchy=BaseHierarchyUpdate(
                    parent_id=relationship.parent_id,
                    child_id=relationship.child_id,
                    inherit=True,
                ),
            )
        except HTTPException as err:
            assert err.status_code == 404
            assert err.detail == "Hierarchy not found."
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_deletes_resource_hierarchy_child(
    add_one_parent_child_resource_relationship,
    register_current_user,
    register_one_protected_child,
):
    """Test deleting a child."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = register_one_protected_child
    relationship = await add_one_parent_child_resource_relationship(child_id)

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        await hierarchy_crud.delete(
            current_user=current_admin_user,
            parent_id=relationship.parent_id,
            child_id=relationship.child_id,
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_admin_user, child_id=child_id
        )
        assert result == []


@pytest.mark.anyio
async def test_user_deletes_resource_hierarchy_child_with_owner_rights(
    add_many_parent_child_resource_relationships,
    register_current_user,
    add_one_test_access_policy,
):
    """Test deleting a child."""
    current_user = await register_current_user(current_user_data_user1)
    _ = add_many_parent_child_resource_relationships
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": child_resource_id8,
            "action": Action.own,
        },
    )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        await hierarchy_crud.delete(
            current_user=current_user,
            parent_id=uuid.UUID(resource_id3),
            child_id=uuid.UUID(child_resource_id8),
        )

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user, child_id=uuid.UUID(child_resource_id8)
        )
        assert result == []


@pytest.mark.anyio
async def test_user_deletes_resource_hierarchy_child_without_owner_rights(
    add_many_parent_child_resource_relationships,
    register_current_user,
    add_one_test_access_policy,
):
    """Test deleting a child."""
    current_user = await register_current_user(current_user_data_user1)
    _ = add_many_parent_child_resource_relationships
    async with ResourceHierarchyCRUD() as hierarchy_crud:
        deleted_rows = await hierarchy_crud.delete(
            current_user=current_user,
            parent_id=uuid.UUID(resource_id3),
            child_id=uuid.UUID(child_resource_id8),
        )
        assert deleted_rows == 0


# Nomenclature:
# ✔︎ implemented
# X missing tests
# - not implemented

# Passing tests:
# ✔︎ admin creates adds a new child to existing parent
# ✔︎ admin creates adds a new child to existing parent with inheritance
# ✔︎ admin creates tries to add a new child with a resource_type that is not allowed as child for the parent
# ✔ admin creates tries to add a child to non-existing parent
# ✔ user creates adds a new child to existing parent with access
# ✔ user creates tries to add a child without owner access to existing parent
# ✔ admin reads single child of one parent
# ✔ admin reads all children of one parent
# ✔ user read returns only allowed children of a parent with read access to parent
# ✔ user tries to read all children of a parent without read access to parent
# ✔ admin reads all relationships (without giving parent_id or child_id) fails
# ✔ admin reads single parent of a child
# ✔ admin reads all parents of a child
# ✔ user read returns only allowed parents of a child with read access to child
# ✔ user tries to read all parents of a child without read access to child
# ✔ user tries to read all parents of a child without read access to parents
# ✔ admin deletes a child
# ✔ user deletes a child with owner access to child
# ✔ user tries to delete a child without owner access to child
# - inheritance of access rights => base CRUD!

# endregion ResourceHierarchy CRUD tests

# region IdentityHierarchy CRUD tests


@pytest.mark.anyio
async def test_read_identity_hierarchy_for_self_sync_uses_exact_link():
    session = Mock(spec=AsyncSession)
    response = Mock()
    parent_id = uuid.uuid4()
    child_id = uuid.uuid4()
    relation = IdentityHierarchy(parent_id=parent_id, child_id=child_id, inherit=True)
    response.all.return_value = [relation]
    session.exec = AsyncMock(return_value=response)
    current_user = CurrentUserData(
        user_id=child_id,
        azure_token_groups=[parent_id],
    )

    relations = await IdentityHierarchyCRUD(session=session).read_for_self_sync(
        current_user, parent_id, child_id
    )

    assert len(relations) == 1
    assert relations[0].parent_id == parent_id
    assert relations[0].child_id == child_id
    session.exec.assert_awaited_once()


@pytest.mark.anyio
async def test_read_identity_hierarchy_for_self_sync_rejects_unclaimed_parent():
    session = Mock(spec=AsyncSession)
    session.exec = AsyncMock()
    parent_id = uuid.uuid4()
    child_id = uuid.uuid4()
    current_user = CurrentUserData(user_id=child_id, azure_token_groups=[])

    relations = await IdentityHierarchyCRUD(session=session).read_for_self_sync(
        current_user, parent_id, child_id
    )

    assert relations == []
    session.exec.assert_not_awaited()


@pytest.mark.anyio
async def test_admin_create_identity_hierarchy(
    register_many_entities, register_current_user, register_one_sub_group
):
    """Test creating a identity hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    identities = register_many_entities[10:]
    parent_id = identities[1].id
    new_child_id = register_one_sub_group

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_admin_user,
            parent_id=parent_id,
            child_id=new_child_id,
        )

    assert created_hierarchy.parent_id == parent_id
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is False


@pytest.mark.anyio
async def test_admin_create_identity_hierarchy_with_inheritance(
    register_many_entities, register_current_user, register_one_sub_group
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    identities = register_many_entities[10:]
    parent_id = identities[1].id
    new_child_id = register_one_sub_group

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_admin_user,
            parent_id=parent_id,
            child_id=new_child_id,
            inherit=True,
        )

    assert created_hierarchy.parent_id == parent_id
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is True


@pytest.mark.anyio
async def test_admin_create_identity_hierarchy_with_not_allowed_child_type(
    register_many_entities, register_current_user, register_one_resource
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    identities = register_many_entities[10:]
    parent_id = identities[1].id
    new_child_id = uuid.uuid4()
    await register_one_resource(resource_id=new_child_id, model=AzureGroup)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=parent_id,
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_create_identity_hierarchy_parent_is_child_to_itself(
    register_many_entities,
    register_current_user,
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    identities = register_many_entities[10:]
    parent_id = identities[1].id

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=parent_id,
                child_id=parent_id,
            )
        except Exception as err:
            assert err.status_code == 409  # type: ignore[attr-defined]
            assert err.detail == "Hierarchy cycle detected."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_create_identity_hierarchy_with_nonexisting_parent(
    register_many_entities, register_current_user, register_one_sub_group
):
    """Test creating a resource hierarchy."""
    current_admin_user = await register_current_user(current_user_data_admin)
    register_many_entities[10:]
    new_child_id = register_one_sub_group

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_admin_user,
                parent_id=uuid.uuid4(),
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_create_identity_hierarchy(
    register_current_user,
    register_many_entities,
    add_one_test_access_policy,
    register_one_sub_group,
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    parent_identity = register_many_entities[11]

    await add_one_test_access_policy(
        {
            "identity_id": str(current_user_data.user_id),
            "resource_id": str(parent_identity.id),
            "action": Action.own,
        },
    )

    new_child_id = register_one_sub_group

    await add_one_test_access_policy(
        {
            "identity_id": current_user_data.user_id,
            "resource_id": str(new_child_id),
            "action": Action.own,
        }
    )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        created_hierarchy = await hierarchy_crud.create(
            current_user=current_user_data,
            parent_id=parent_identity.id,
            child_id=new_child_id,
        )

    assert created_hierarchy.parent_id == parent_identity.id
    assert created_hierarchy.child_id == new_child_id
    assert created_hierarchy.inherit is False


@pytest.mark.anyio
async def test_user_create_identity_hierarchy_without_access(
    register_current_user, register_many_entities, register_one_sub_group
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    parent_identity = register_many_entities[11]
    new_child_id = register_one_sub_group

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_user_data,
                parent_id=parent_identity.id,
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_user_create_identity_hierarchy_without_access_to_child(
    register_current_user,
    register_many_entities,
    add_one_test_access_policy,
    register_one_sub_group,
):
    """Test creating a resource hierarchy."""
    current_user_data = await register_current_user(current_user_data_user1)
    parent_identity = register_many_entities[11]

    await add_one_test_access_policy(
        {
            "identity_id": str(current_user_data.user_id),
            "resource_id": str(parent_identity.id),
            "action": Action.own,
        },
    )

    new_child_id = register_one_sub_group

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.create(
                current_user=current_user_data,
                parent_id=parent_identity.id,
                child_id=new_child_id,
            )
        except Exception as err:
            assert err.status_code == 403  # type: ignore[attr-defined]
            assert err.detail == "Forbidden."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_reads_identity_hierarchy_single_child_of_a_parent(
    add_one_parent_child_identity_relationship,
    register_current_user,
    register_one_sub_group,
):
    """Test reading all children of a parent identity."""
    current_admin_user = await register_current_user(current_user_data_admin)
    new_child_id = register_one_sub_group
    relationship = await add_one_parent_child_identity_relationship(new_child_id)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user,
            parent_id=relationship.parent_id,
        )

    assert len(read_relation) == 1
    assert read_relation[0].child_id == new_child_id
    assert read_relation[0].parent_id == relationship.parent_id
    assert read_relation[0].inherit == relationship.inherit


@pytest.mark.anyio
async def test_admin_reads_identity_hierarchy_multiple_children_of_a_parent(
    add_many_parent_child_identity_relationships,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user, parent_id=uuid.UUID(identity_id_group2)
        )

    expected_children = [
        many_test_child_identities[0],
        many_test_child_identities[3],
        many_test_child_identities[4],
        many_test_child_identities[8],
    ]

    assert len(read_relation) == 4
    for relation, expected in zip(read_relation, expected_children):
        assert relation.parent_id == uuid.UUID(identity_id_group2)
        assert relation.child_id == uuid.UUID(expected["id"])
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_allowed_children_of_a_parent(
    add_many_parent_child_identity_relationships,
    register_current_user,
    add_one_test_access_policy,
):
    """Test reading all children of a parent identity."""
    current_user = await register_current_user(current_user_data_user3)

    access_to_children_ids = [
        child_identity_id1,
        child_identity_id4,
        child_identity_id5,
        child_identity_id9,
    ]
    for child_id in access_to_children_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": child_id,
                "action": Action.read,
            },
        )
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": identity_id_group2,
            "action": Action.read,
        },
    )

    async with AccessPolicyCRUD() as policy_crud:
        await policy_crud.read(
            current_user=CurrentUserData(**current_user_data_admin),
            # current_user=current_user,
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_user, parent_id=uuid.UUID(identity_id_group2)
        )

    assert len(read_relation) == 4
    for relation, expected_child_id in zip(read_relation, access_to_children_ids):
        assert relation.parent_id == uuid.UUID(identity_id_group2)
        assert relation.child_id == uuid.UUID(expected_child_id)
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_children_of_a_parent_without_parent_access(
    add_many_parent_child_identity_relationships,
    register_current_user,
    add_many_test_access_policies,
):
    """Test reading all children of a parent resource."""
    current_user_data = await register_current_user(current_user_data_user2)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user_data, parent_id=uuid.UUID(identity_id_group2)
        )
        assert result == []


@pytest.mark.anyio
async def test_admin_reads_identity_hierarchy_all_relationships(
    add_many_parent_child_identity_relationships,
    register_current_user,
):
    """Test reading all children of a parent identity."""
    current_admin_user = await register_current_user(current_user_data_admin)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.read(current_user=current_admin_user)
        except Exception as err:
            assert err.status_code == 404  # type: ignore[attr-defined]
            assert err.detail == "Hierarchy not found."  # type: ignore[attr-defined]
        else:
            pytest.fail("No HTTPexception raised!")


@pytest.mark.anyio
async def test_admin_reads_identity_hierarchy_single_parent_of_child(
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent identity."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = uuid.uuid4()
    relationship = await add_one_parent_child_identity_relationship(child_id)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user,
            child_id=relationship.child_id,
        )

    assert len(read_relation) == 1
    assert read_relation[0].child_id == child_id
    assert read_relation[0].parent_id == relationship.parent_id
    assert read_relation[0].inherit == relationship.inherit


@pytest.mark.anyio
async def test_admin_reads_identity_hierarchy_multiple_parents_of_a_child(
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = uuid.uuid4()
    group_ids = [
        identity_id_group1,
        identity_id_group2,
        identity_id_group3,
    ]
    for parent in group_ids:
        await add_one_parent_child_identity_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_admin_user, child_id=child_id
        )

    assert len(read_relation) == 3
    for relation, expected_parent_id in zip(read_relation, group_ids):
        assert relation.parent_id == uuid.UUID(expected_parent_id)
        assert relation.child_id == child_id
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_allowed_parents_of_a_child(
    add_one_test_access_policy,
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = uuid.uuid4()
    access_to_parent_ids = [
        identity_id_group1,
        identity_id_group3,
    ]

    for parent_id in access_to_parent_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": parent_id,
                "action": Action.read,
            },
            model=Group,
        )

    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.read,
        },
        model=User,
    )

    for parent in access_to_parent_ids:
        await add_one_parent_child_identity_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        read_relation = await hierarchy_crud.read(
            current_user=current_user, child_id=child_id
        )

    assert len(read_relation) == 2
    for relation, expected_parent_id in zip(read_relation, access_to_parent_ids):
        assert relation.parent_id == uuid.UUID(expected_parent_id)
        assert relation.child_id == child_id
        assert relation.inherit is False


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_allowed_parents_without_access_to_child(
    add_one_test_access_policy,
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = uuid.uuid4()
    access_to_parent_ids = [
        identity_id_group1,
        identity_id_group3,
    ]

    for parent_id in access_to_parent_ids:
        await add_one_test_access_policy(
            {
                "identity_id": current_user.user_id,
                "resource_id": parent_id,
                "action": Action.read,
            },
            model=Group,
        )
    for parent in access_to_parent_ids:
        await add_one_parent_child_identity_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(current_user=current_user, child_id=child_id)
        assert result == []


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_allowed_parents_without_access_to_parents(
    add_one_test_access_policy,
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_user = await register_current_user(current_user_data_user3)
    child_id = uuid.uuid4()
    parent_ids = [
        identity_id_group1,
        identity_id_group3,
    ]

    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": str(child_id),
            "action": Action.read,
        },
        model=Group,
    )
    for parent in parent_ids:
        await add_one_parent_child_identity_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(current_user=current_user, child_id=child_id)
    assert result == []


@pytest.mark.anyio
async def test_user_reads_identity_hierarchy_all_parents_of_a_child_without_access(
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test reading all children of a parent resource."""
    current_user_data = await register_current_user(current_user_data_user2)
    child_id = uuid.uuid4()
    parent_ids = [
        identity_id_group1,
        identity_id_group3,
    ]

    for parent in parent_ids:
        await add_one_parent_child_identity_relationship(
            child_id, parent_id=uuid.UUID(parent)
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user_data, child_id=child_id
        )
        assert result == []


@pytest.mark.anyio
async def test_admin_deletes_identity_hierarchy_child(
    add_one_parent_child_identity_relationship,
    register_current_user,
):
    """Test deleting a child."""
    current_admin_user = await register_current_user(current_user_data_admin)
    child_id = uuid.uuid4()
    relationship = await add_one_parent_child_identity_relationship(child_id)

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        await hierarchy_crud.delete(
            current_user=current_admin_user,
            parent_id=relationship.parent_id,
            child_id=relationship.child_id,
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_admin_user, child_id=child_id
        )
        assert result == []


@pytest.mark.anyio
async def test_user_deletes_identity_hierarchy_child_with_owner_rights(
    add_many_parent_child_identity_relationships,
    register_current_user,
    add_one_test_access_policy,
):
    """Test deleting a child."""
    current_user = await register_current_user(current_user_data_user1)
    _ = add_many_parent_child_identity_relationships
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": child_identity_id5,
            "action": Action.own,
        },
        model=User,
    )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        await hierarchy_crud.delete(
            current_user=current_user,
            parent_id=uuid.UUID(identity_id_group2),
            child_id=uuid.UUID(child_identity_id5),
        )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user, child_id=uuid.UUID(child_identity_id5)
        )
        assert result == []


@pytest.mark.anyio
async def test_admin_tries_to_delete_identity_hierarchy_without_parent_id_and_child_id(
    add_many_parent_child_identity_relationships,
    register_current_user,
    add_one_test_access_policy,
):
    """Test deleting a child."""
    current_user = await register_current_user(current_user_data_admin)
    _ = add_many_parent_child_identity_relationships
    await add_one_test_access_policy(
        {
            "identity_id": current_user.user_id,
            "resource_id": child_identity_id5,
            "action": Action.own,
        },
        model=User,
    )

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        try:
            await hierarchy_crud.delete(
                current_user=current_user,
            )
        except Exception as err:
            assert err.status_code == 422  # type: ignore[attr-defined]
            assert err.detail == "At least one of parent_id and child_id are required."  # type: ignore[attr-defined]

    async with IdentityHierarchyCRUD() as hierarchy_crud:
        result = await hierarchy_crud.read(
            current_user=current_user, child_id=uuid.UUID(child_identity_id5)
        )
        assert result[0].child_id == uuid.UUID(child_identity_id5)
        assert result[0].parent_id == uuid.UUID(identity_id_group2)


@pytest.mark.anyio
async def test_user_deletes_identity_hierarchy_child_without_owner_rights(
    add_many_parent_child_identity_relationships,
    register_current_user,
    # add_one_test_access_policy,
):
    """Test deleting a child."""
    current_user = await register_current_user(current_user_data_user1)
    _ = add_many_parent_child_identity_relationships
    async with IdentityHierarchyCRUD() as hierarchy_crud:
        deleted_rows = await hierarchy_crud.delete(
            current_user=current_user,
            parent_id=uuid.UUID(identity_id_group2),
            child_id=uuid.UUID(child_identity_id5),
        )
        assert deleted_rows == 0


# endregion IdentityHierarchy CRUD tests
