from typing import (
    Any,
    AsyncGenerator,
    Awaitable,
    Callable,
    Generator,
    List,
    Optional,
    cast,
)
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from core.authentication.base import VerifiedIdentity
from core.cache import encryption, redis_session_client
from core.databases import postgres_async_engine  # should be SQLite here only!
from core.security import (
    CurrentAccessToken,
    Guards,
    LinkedInGuard,
    MicrosoftGuard,
    check_token_against_guards,
    provide_http_token_payload,
)
from core.types import Action, CurrentUserData, GuardTypes, IdentityType, ResourceType
from crud.access import (
    AccessLoggingCRUD,
    AccessPolicyCRUD,
    IdentityHierarchyCRUD,
    ResourceHierarchyCRUD,
)
from crud.base import BaseCRUD
from crud.identity import GroupCRUD, UserCRUD
from main import fastapi_app
from models.access import (
    AccessLog,
    AccessLogCreate,
    AccessPolicyCreate,
    AccessPolicyRead,
    IdentifierTypeLink,
)
from models.base import BaseSQLModel
from models.identity import Group, User, UserRead
from models.protected_resource import ProtectedChild, ProtectedResource
from tests.utils import (
    current_user_data_admin,
    identity_id_group2,
    many_azure_user_accounts,
    many_current_users_data,
    many_entity_type_links,
    many_resource_ids,
    many_test_access_logs,
    many_test_azure_users,
    many_test_child_identities,
    many_test_child_resource_entities,
    many_test_groups,
    many_test_policies,
    many_test_sub_groups,
    many_test_sub_sub_groups,
    many_test_ueber_groups,
    parent_resource_id,
    token_admin,
)

CurrentUserFactory = Callable[..., Awaitable[CurrentUserData]]
ParentAccessFactory = Callable[..., Awaitable[UUID]]


@pytest.fixture(scope="session")
def anyio_backend():
    """Use asyncio backend for pytest."""
    return "asyncio"


@pytest.fixture(scope="session")
def client() -> Generator[TestClient, None, None]:
    """Returns a TestClient instance."""
    yield TestClient(fastapi_app)


@pytest.fixture(scope="session")
async def async_client(client: TestClient) -> AsyncGenerator[AsyncClient, None]:
    """Returns an AsyncClient instance."""
    async with AsyncClient(
        transport=ASGITransport(app=fastapi_app), base_url=client.base_url
    ) as async_client:
        yield async_client


@pytest.fixture(scope="function", autouse=True)
async def run_migrations() -> AsyncGenerator[None, None]:
    """Runs the migrations before each test function."""
    async with postgres_async_engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    yield

    async with postgres_async_engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.drop_all)
    await postgres_async_engine.dispose()


@pytest.fixture(scope="function")
async def get_async_test_session() -> AsyncGenerator[AsyncSession, None]:
    """Provides a database session."""
    print("=== get_async_test_session started ===")
    async_session = async_sessionmaker(
        bind=postgres_async_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with async_session() as session:
        yield session
        await session.close()
    print("=== get_async_test_session ended ===")


@pytest.fixture(scope="function")
def mocked_provide_http_token_payload(request: Any) -> Optional[dict[str, Any]]:
    """Returns a mocked token payload."""
    # print("=== conftest - mocked_provide_http_token_payload - request ===")
    # pprint(request.param)
    # return request.param
    if request and hasattr(request, "param"):
        return request.param
    else:
        return None

    # def inner():
    #     # if request:
    #     #     return request.param
    #     # else:
    #     #     return {}
    #     return {**request.param}

    # return inner


@pytest.fixture(scope="function")
def app_override_provide_http_token_payload(
    mocked_provide_http_token_payload: Optional[dict[str, Any]],
) -> Generator[Any, None, None]:
    """Returns the FastAPI app with dependency override for provide_http_token_payload."""
    fastapi_app.dependency_overrides[provide_http_token_payload] = (
        lambda: mocked_provide_http_token_payload
    )
    yield fastapi_app
    fastapi_app.dependency_overrides = {}


@pytest.fixture(scope="function")
async def current_test_user(
    mocked_provide_http_token_payload: dict[str, Any],
) -> CurrentUserData:
    """Returns the current test user."""
    token = CurrentAccessToken(mocked_provide_http_token_payload)
    return await token.provides_current_user()


@pytest.fixture(scope="function")
def mock_guards() -> Generator[
    Callable[[List[str], List[str], List[UUID]], GuardTypes],
    None,
    None,
]:
    """Mocks the guards for the routes."""

    def _mock_guards(
        scopes: List[str] = [],
        roles: List[str] = [],
        groups: List[UUID] = [],
    ):
        return Guards(MicrosoftGuard(scopes=scopes, roles=roles, groups=groups))()

    yield _mock_guards


# @pytest.fixture(scope="function")
# async def add_one_test_user(get_async_test_session: AsyncSession) -> User:
#     """Adds a test user to the database."""
#     session = get_async_test_session
#     user = User(**many_test_azure_users[0])
#     session.add(user)
#     await session.commit()
#     await session.refresh(user)

#     yield user


# @pytest.fixture(scope="function")
# async def add_one_test_user_with_groups(get_async_test_session: AsyncSession) -> User:
#     """Adds a tst user with group membership to the database."""
#     async with UserCRUD() as crud:
#         user, _ = await crud.azure_user_self_sign_up(
#             many_test_azure_users[0]["azure_user_id"],
#             many_test_azure_users[0]["azure_tenant_id"],
#             token_payload_many_groups["groups"],
#         )

#     yield user


# Converts from the identity provider (azure) to current_user in application and adds user to database
@pytest.fixture(scope="function")
async def current_user_from_azure_token():
    """Returns a mock current user based on provided payload and adds to user database."""

    async def _current_user_from_azure_token(
        token_payload: Optional[dict[str, Any] | VerifiedIdentity] = None,
    ) -> CurrentUserData:
        if token_payload is None:
            token_payload = token_admin
        if isinstance(token_payload, VerifiedIdentity):
            current_user = await check_token_against_guards(
                token_payload,
                Guards(MicrosoftGuard(), LinkedInGuard())(),
            )
            assert current_user is not None
            return current_user
        token = CurrentAccessToken(token_payload)
        return await token.provides_current_user()

    yield _current_user_from_azure_token


@pytest.fixture(scope="function")
async def setup_redis_session_data():
    """Fixture to set up session data in Redis."""
    sessions = []
    for azure_user_account in many_azure_user_accounts:
        session_id = uuid4()
        sessions.append({session_id: {"microsoftAccount": azure_user_account}})
        redis_key = f"session:{session_id}"
        redis_session_client.json().set(
            redis_key,
            ".",
            {
                "microsoftAccount": encryption.encrypt(
                    redis_key, "$.microsoftAccount", azure_user_account
                )
            },
        )
    yield sessions
    # Clean up after the test
    for session in sessions:
        redis_session_client.json().delete(f"session:{next(iter(session))}")


async def register_entity_to_identifier_type_link_table(
    entity_id: UUID, model: type[BaseSQLModel] = ProtectedResource
):
    """Registers an identity to the identifier link table."""
    async with BaseCRUD(model) as crud:
        session = cast(AsyncSession, crud.session)
        statement = crud._add_identifier_type_link_to_session(entity_id)
        await session.exec(statement)
        await session.commit()

    return


# @pytest.fixture(scope="function")
# async def register_many_entities():
#     """Registers many entities (resources and identities) with id and their type in the database."""

#     print("=== register_many_entities - many_entity_type_links ===")
#     pprint(many_entity_type_links)

#     for entity_id, entity_type in many_entity_type_links:
#         await register_entity_to_identifier_type_link_table(UUID(entity_id), entity_type)

#     yield many_entity_type_links


# mocks the current user and registers in identity link table
@pytest.fixture(scope="function")
async def register_current_user():
    """Returns a mock current user and registers in identity link table.

    If no `current_user_data` is provided, it registers a default admin user.
    """

    async def _register_current_user(
        current_user_data: Optional[dict[str, Any]] = None,
    ) -> CurrentUserData:
        current_user = CurrentUserData(**(current_user_data or current_user_data_admin))
        await register_entity_to_identifier_type_link_table(current_user.user_id, User)
        return current_user

    yield _register_current_user


# mocks the many current user and registers in identity link table
@pytest.fixture(scope="function")
async def register_many_current_users():
    """Returns a mock current user and registers in identity link table."""

    current_users = []
    for current_user_data in many_current_users_data:
        current_user_data = CurrentUserData(**current_user_data)
        await register_entity_to_identifier_type_link_table(
            current_user_data.user_id, User
        )
        current_users.append(current_user_data)

    yield current_users


# TBD: turn input into dict? But what about the model?
@pytest.fixture(scope="function")
async def register_one_resource():
    """Registers a resource id and its type in the database."""

    async def _register_one_resource(resource_id: UUID, model: type[BaseSQLModel]):
        await register_entity_to_identifier_type_link_table(resource_id, model)

    yield _register_one_resource


@pytest.fixture(scope="function")
async def register_many_resources():
    """Registers many protected resources with id and its type in the database."""

    for resource_id in many_resource_ids:
        await register_entity_to_identifier_type_link_table(
            UUID(resource_id), ProtectedResource
        )

    yield many_resource_ids


@pytest.fixture(scope="function")
async def register_one_protected_child():
    """Registers many protected resources with id and its type in the database."""

    child_id = uuid4()
    await register_entity_to_identifier_type_link_table(child_id, ProtectedChild)

    yield child_id


# TBD: turn input into dict?
@pytest.fixture(scope="function")
async def register_one_identity():
    """Registers a resource id and its type in the database."""

    async def _register_one_identity(
        identity_id: UUID | None = None, model: type[BaseSQLModel] = Group
    ):
        """Registers a resource id and its type in the database."""
        identity_id = identity_id or uuid4()
        await register_entity_to_identifier_type_link_table(identity_id, model)
        return identity_id

    yield _register_one_identity


@pytest.fixture(scope="function")
async def register_one_sub_group():
    """Registers many protected resources with id and its type in the database."""

    child_id = uuid4()
    await register_entity_to_identifier_type_link_table(child_id, Group)

    yield child_id


# @pytest.fixture(scope="function")
# async def register_many_identities():
#     """Registers many protected resources with id and its type in the database."""

#     many_registered_identity_ids = []
#     for identity in many_identity_ids:
#         await register_entity_to_identifier_type_link_table(
#             UUID(identity["id"]), IdentityType.get_model(identity["type"])
#         )
#         many_registered_identity_ids.append(UUID(identity["id"]))

#     yield many_registered_identity_ids


@pytest.fixture(scope="function")
async def register_many_entities(get_async_test_session: AsyncSession):
    """Registers many protected resources with id and its type in the database."""

    session = get_async_test_session

    identity_type_links = []
    for entity in many_entity_type_links:
        entity_instance = IdentifierTypeLink(**{**entity, "id": UUID(entity["id"])})
        session.add(entity_instance)
        await session.commit()
        await session.refresh(entity_instance)
        identity_type_links.append(entity_instance)

    yield identity_type_links


# def get_model(resource_type: ResourceType) -> Type[SQLModel]:
#     """Returns the model based on the model enum."""
#     return models[model_enum.value]


# for entity in many_entity_type_links:
#     await register_entity_to_identifier_type_link_table(
#         UUID(entity["id"]), entity["type"]
#     )

# yield many_entity_type_links


@pytest.fixture(scope="function")
async def access_to_one_parent(
    current_user_from_azure_token, mocked_provide_http_token_payload
):
    """Fixture for registering a parent and adds a write policy for a the current user token to the database."""

    async def _access_to_one_parent(
        # model: Union["ResourceType", "IdentityType"], current_user: CurrentUserData
        model: type[BaseSQLModel],
        token_payload: Optional[dict[str, Any]] = None,
    ):
        """Registers a parent and adds a write policy for a the current user token to the database."""
        public = True if not token_payload else False
        token_payload = token_payload or mocked_provide_http_token_payload
        current_user = await current_user_from_azure_token(token_payload)

        parent_id = uuid4()

        await register_entity_to_identifier_type_link_table(parent_id, model)
        if public:
            access_policy = {
                "resource_id": str(parent_id),
                "public": True,
                "action": Action.write,
            }
        else:
            access_policy = {
                "resource_id": str(parent_id),
                "identity_id": str(current_user.user_id),
                "action": Action.write,
            }
        await add_test_access_policy(
            access_policy, CurrentUserData(**current_user_data_admin)
        )

        return parent_id

    yield _access_to_one_parent


async def add_test_access_policy(
    policy: dict[str, Any],
    current_user: Optional[CurrentUserData] = None,
    model: type[BaseSQLModel] = ProtectedResource,
):
    """Adds a test policy to the database."""
    async with AccessPolicyCRUD() as crud:
        if current_user is None:
            current_user = CurrentUserData(**current_user_data_admin)
        await register_entity_to_identifier_type_link_table(
            UUID(policy["resource_id"]), model
        )
        created_policy = await crud.create(AccessPolicyCreate(**policy), current_user)
        return created_policy


@pytest.fixture(scope="function")
async def add_one_test_access_policy():
    """Fixture for adding test policies."""

    # TBD: refactor policy from type dict to AccessPolicyCreate
    async def _add_one_test_access_policy(
        policy: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        model: type[BaseSQLModel] = ProtectedResource,
    ):
        """Adds test policies to the database."""
        return await add_test_access_policy(policy, current_user, model)
        # async with AccessPolicyCRUD() as crud:
        #     if current_user is None:
        #         current_user = CurrentUserData(**current_user_data_admin)
        #     await register_entity_to_identifier_type_link_table(
        #         UUID(policy["resource_id"]), ProtectedResource
        #     )
        #     policy = await crud.create(AccessPolicyCreate(**policy), current_user)
        #     return policy

    yield _add_one_test_access_policy


@pytest.fixture(scope="function")
async def add_many_test_access_policies(
    register_many_current_users,
    register_many_resources,
) -> AsyncGenerator[List[AccessPolicyRead], None]:
    """Adds a category to the database."""
    mocked_admin_user = CurrentUserData(**current_user_data_admin)
    async with AccessPolicyCRUD() as crud:
        policies = []
        for policy in many_test_policies:
            added_policy = await crud.create(
                AccessPolicyCreate(**policy), mocked_admin_user
            )
            policies.append(added_policy)
    policies = sorted(policies, key=lambda x: x.id)

    yield policies


async def add_test_access_log(access_log: dict[str, Any]) -> AccessLog:
    """Adds a test access log to the database."""
    async with AccessLoggingCRUD() as crud:
        access_log_instance = AccessLogCreate(**access_log)
        created_access_log = await crud.create(access_log_instance)
        return created_access_log


@pytest.fixture(scope="function")
async def add_one_test_access_log():
    """Adds a test access log to the database."""

    async def _add_one_test_access_log(access_log: dict[str, Any]) -> AccessLog:
        access_log_instance = await add_test_access_log(access_log)
        return access_log_instance

    yield _add_one_test_access_log


@pytest.fixture(scope="function")
async def add_many_test_access_logs(
    register_many_current_users,
    register_many_resources,
) -> AsyncGenerator[List[AccessLog], None]:
    """Adds many test access logs to the database."""

    access_logs = []
    for access_log in many_test_access_logs:
        access_log_instance = await add_test_access_log(access_log)
        access_logs.append(access_log_instance)

    access_logs = sorted(access_logs, key=lambda x: x.id)

    yield access_logs


async def add_parent_child_resource_relationship(
    parent_id: UUID,
    child_id: UUID,
    child_type: ResourceType = ResourceType.protected_child,
    inherit: bool = False,
):
    """Adds a parent-child relationship to the resource hierarchy table."""
    await register_entity_to_identifier_type_link_table(
        child_id, ResourceType.get_model(child_type)
    )  # TBD: pass the model here - or refactor register_entity_to_identifier_type_link_table() to use type
    async with ResourceHierarchyCRUD() as crud:
        created_relationship = await crud.create(
            current_user=CurrentUserData(**current_user_data_admin),
            parent_id=parent_id,
            child_id=child_id,
            inherit=inherit,
        )
    return created_relationship


@pytest.fixture(scope="function")
async def add_one_parent_child_resource_relationship(
    register_many_resources: list[UUID],
):
    """Adds a parent-child resource relationship to the database."""

    registered_resources = register_many_resources

    async def _add_one_parent_child_resource_relationship(
        child_id: UUID,
        parent_id: UUID = registered_resources[0],
        type: ResourceType = ResourceType.protected_child,
        inherit: bool = False,
    ):
        """Adds a parent-child relationship to the database."""
        return await add_parent_child_resource_relationship(
            parent_id, child_id, type, inherit
        )

    yield _add_one_parent_child_resource_relationship


@pytest.fixture(scope="function")
async def add_many_parent_child_resource_relationships(
    # register_many_resources: list[UUID],
):
    """Adds many parent-child relationships to the resource hierarchy table."""

    await register_entity_to_identifier_type_link_table(
        UUID(parent_resource_id), ProtectedResource
    )
    for resource_id in many_resource_ids:
        await register_entity_to_identifier_type_link_table(
            UUID(resource_id), ProtectedChild
        )

    relationships = []
    for child in many_test_child_resource_entities:
        relationship = await add_parent_child_resource_relationship(
            UUID(parent_resource_id), UUID(child["id"]), ResourceType(child["type"])
        )
        relationships.append(relationship)
    yield relationships


async def add_parent_child_identity_relationship(
    parent_id: UUID,
    child_id: UUID,
    child_type: IdentityType = IdentityType.group,
    inherit: bool = False,
):
    """Adds a parent-child relationship to the identity hierarchy table."""
    await register_entity_to_identifier_type_link_table(
        child_id, IdentityType.get_model(child_type)
    )
    current_user = CurrentUserData(**current_user_data_admin)
    await register_entity_to_identifier_type_link_table(current_user.user_id, User)

    async with IdentityHierarchyCRUD() as crud:
        created_relationship = await crud.create(
            current_user=current_user,
            parent_id=parent_id,
            child_id=child_id,
            inherit=inherit,
        )
    return created_relationship


@pytest.fixture(scope="function")
async def add_one_parent_child_identity_relationship(
    register_many_entities: List[IdentifierTypeLink],
):
    """Adds a parent-child identity relationship to the database."""

    registered_identities = register_many_entities[10:]
    parent_id = registered_identities[1].id

    async def _add_one_parent_child_identity_relationship(
        child_id: UUID,
        parent_id: UUID = parent_id,
        child_type: IdentityType = IdentityType.group,
        inherit: bool = False,
    ):
        """Adds a parent-child relationship to the database."""
        return await add_parent_child_identity_relationship(
            parent_id, child_id, child_type, inherit
        )

    yield _add_one_parent_child_identity_relationship


@pytest.fixture(scope="function")
async def add_many_parent_child_identity_relationships(
    register_many_entities: List[IdentifierTypeLink],
):
    """Adds many parent-child relationships to the identity hierarchy table."""

    parent_id = identity_id_group2
    relationships = []
    children_for_group = [
        many_test_child_identities[0],
        many_test_child_identities[3],
        many_test_child_identities[4],
        many_test_child_identities[8],
    ]
    for child in children_for_group:
        relationship = await add_parent_child_identity_relationship(
            UUID(parent_id), UUID(child["id"]), IdentityType(child["type"])
        )
        relationships.append(relationship)
    # TBD: add more hierarchy levels!
    yield relationships


# Adds a test user based on identity provider token payload to database and returns the user
@pytest.fixture(scope="function")
# async def add_one_azure_test_user(current_user_from_azure_token: User):
async def add_one_azure_test_user(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds many test users to the database."""

    # async def _add_one_azure_test_user(
    #     user_number: int = None, token_payload: dict = None
    # ) -> UserRead:
    async def _add_one_azure_test_user(user_number: int = 0) -> UserRead:
        # await add_test_access_policy(
        #     {
        #         "identity_id": current_user_from_azure_token().user_id,
        #         "resource_id": **many_test_azure_users[user_number]["id"],
        #         "action": "own",
        #     }
        # )
        # TBD: Fix that the current_user is not the same as the many_test_azure_users[user_number]!
        # therefore access policy missing form current_user to the created user.
        async with UserCRUD() as crud:
            user, _status_code = await crud.azure_user_self_sign_up(
                **many_test_azure_users[user_number]
            )
        return user

    yield _add_one_azure_test_user


# Adds many test users based on identity provider token payloads to database and returns the users
@pytest.fixture(scope="function")
async def add_many_azure_test_users():
    """Adds many test users to the database."""

    async def _add_many_azure_test_users() -> List[UserRead]:
        users = []
        for user in many_test_azure_users:
            async with UserCRUD() as crud:
                user, _ = await crud.azure_user_self_sign_up(**user)
            users.append(user)
        users = sorted(users, key=lambda x: x.id)
        return users

    yield _add_many_azure_test_users


async def add_test_ueber_group(
    current_user_from_azure_token: CurrentUserFactory,
    ueber_group: dict[str, Any],
    current_user: Optional[CurrentUserData] = None,
    # parent_id: UUID = None,
    # inherit: bool = False,
):
    """Adds a test ueber-group to the database."""

    if not current_user:
        current_user = await current_user_from_azure_token()
    async with GroupCRUD() as crud:
        added_ueber_group = await crud.create(
            ueber_group,
            current_user,  # , parent_id, inherit
        )

    return added_ueber_group


@pytest.fixture(scope="function")
async def add_one_test_ueber_group(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds a test ueber-group to the database."""

    async def _add_one_test_ueber_group(
        ueber_group: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        # parent_id: UUID = None,
        # inherit: bool = False,
    ):
        return await add_test_ueber_group(
            current_user_from_azure_token,
            ueber_group,
            current_user,
            # parent_id,
            # inherit,
        )

    yield _add_one_test_ueber_group


@pytest.fixture(scope="function")
async def add_many_test_ueber_groups(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds test ueber-groups to the database."""

    async def _add_many_test_ueber_groups(
        token_payload: Optional[dict[str, Any]] = None,
    ):
        ueber_groups = []
        for ueber_group in many_test_ueber_groups:
            current_user = await current_user_from_azure_token(token_payload)
            async with GroupCRUD() as crud:
                added_ueber_group = await crud.create(ueber_group, current_user)
            ueber_groups.append(added_ueber_group)

        ueber_groups = sorted(ueber_groups, key=lambda x: x.id)

        return ueber_groups

    yield _add_many_test_ueber_groups


async def add_test_group(
    current_user_from_azure_token: CurrentUserFactory,
    group: dict[str, Any],
    current_user: Optional[CurrentUserData] = None,
    # parent_id: UUID = None,
    # inherit: bool = False,
):
    """Adds a test group to the database."""

    if not current_user:
        current_user = await current_user_from_azure_token()
    async with GroupCRUD() as crud:
        added_group = await crud.create(group, current_user)  # , parent_id, inherit

    return added_group


@pytest.fixture(scope="function")
async def add_one_test_group(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds a test group to the database."""

    async def _add_one_test_group(
        group: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        # parent_id: UUID = None,
        # inherit: bool = False,
    ):
        return await add_test_group(
            current_user_from_azure_token,
            group,
            current_user,
            # parent_id,
            # inherit,
        )

    yield _add_one_test_group


@pytest.fixture(scope="function")
async def add_many_test_groups(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds test groups to the database."""

    async def _add_many_test_groups(token_payload: Optional[dict[str, Any]] = None):
        groups = []
        for group in many_test_groups:
            current_user = await current_user_from_azure_token(token_payload)
            async with GroupCRUD() as crud:
                added_group = await crud.create(group, current_user)
            groups.append(added_group)

        groups = sorted(groups, key=lambda x: x.id)

        return groups

    yield _add_many_test_groups


async def add_test_sub_group(
    current_user_from_azure_token: CurrentUserFactory,
    sub_group: dict[str, Any],
    current_user: Optional[CurrentUserData] = None,
    parent_id: Optional[UUID] = None,
    inherit: bool = False,
):
    """Adds a test sub-group to the database."""

    if not current_user:
        current_user = await current_user_from_azure_token()
    async with GroupCRUD() as crud:
        added_sub_group = await crud.create(
            sub_group,
            current_user,
            hierarchies=crud.parent_hierarchies(parent_id, inherit),
        )

    return added_sub_group


@pytest.fixture(scope="function")
async def add_one_test_sub_group(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds a test sub-group to the database."""

    async def _add_one_test_sub_group(
        sub_group: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        parent_id: Optional[UUID] = None,
        inherit: bool = False,
    ):
        return await add_test_sub_group(
            current_user_from_azure_token,
            sub_group,
            current_user,
            parent_id,
            inherit,
        )

    yield _add_one_test_sub_group


@pytest.fixture(scope="function")
async def add_many_test_sub_groups(
    current_user_from_azure_token: CurrentUserFactory,
    access_to_one_parent: ParentAccessFactory,
):
    """Adds test sub-groups to the database."""

    async def _add_many_test_sub_groups(token_payload: Optional[dict[str, Any]] = None):
        sub_groups = []
        parent_identity_id = await access_to_one_parent(Group)
        for sub_group in many_test_sub_groups:
            current_user = await current_user_from_azure_token(token_payload)
            async with GroupCRUD() as crud:
                added_sub_group = await crud.create(
                    sub_group,
                    current_user,
                    hierarchies=crud.parent_hierarchies(parent_identity_id),
                )
            sub_groups.append(added_sub_group)

        sub_groups = sorted(sub_groups, key=lambda x: x.id)

        return sub_groups

    yield _add_many_test_sub_groups


async def add_test_sub_sub_group(
    current_user_from_azure_token: CurrentUserFactory,
    sub_sub_group: dict[str, Any],
    current_user: Optional[CurrentUserData] = None,
    # parent_id: UUID = None,
    # inherit: bool = False,
):
    """Adds a test sub-sub-group to the database."""

    if not current_user:
        current_user = await current_user_from_azure_token()
    async with GroupCRUD() as crud:
        added_sub_sub_group = await crud.create(
            sub_sub_group,
            current_user,  # , parent_id, inherit
        )

    return added_sub_sub_group


@pytest.fixture(scope="function")
async def add_one_test_sub_sub_group(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Adds a test sub-sub-group to the database."""

    async def _add_one_test_sub_sub_group(
        sub_sub_group: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        # parent_id: UUID = None,
        # inherit: bool = False,
    ):
        return await add_test_sub_sub_group(
            current_user_from_azure_token,
            sub_sub_group,
            current_user,
            # parent_id,
            # inherit,
        )

    yield _add_one_test_sub_sub_group


@pytest.fixture(scope="function")
async def add_many_test_sub_sub_groups(
    current_user_from_azure_token: CurrentUserFactory,
    access_to_one_parent: ParentAccessFactory,
):
    """Adds test sub-sub-groups to the database."""

    async def _add_many_test_sub_sub_groups(
        token_payload: Optional[dict[str, Any]] = None,
    ):
        sub_sub_groups = []
        parent_identity_id = await access_to_one_parent(Group)
        for sub_sub_group in many_test_sub_sub_groups:
            current_user = await current_user_from_azure_token(token_payload)
            async with GroupCRUD() as crud:
                added_sub_sub_group = await crud.create(
                    sub_sub_group,
                    current_user,
                    hierarchies=crud.parent_hierarchies(parent_identity_id),
                )
            sub_sub_groups.append(added_sub_sub_group)

        sub_sub_groups = sorted(sub_sub_groups, key=lambda x: x.id)

        return sub_sub_groups

    yield _add_many_test_sub_sub_groups


# Generic resource fixtures for testing


@pytest.fixture(scope="function")
async def add_one_test_resource(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Generic fixture to add one test resource to the database."""

    async def _add_one_test_resource(
        crud_class,
        resource_data: dict[str, Any],
        current_user: Optional[CurrentUserData] = None,
        parent_id: Optional[UUID] = None,
    ):
        """Adds a single test resource using the provided CRUD class."""
        if not current_user:
            current_user = await current_user_from_azure_token()

        async with crud_class() as crud:
            added_resource = await crud.create(
                resource_data,
                current_user,
                hierarchies=crud.parent_hierarchies(parent_id),
            )

        return added_resource

    yield _add_one_test_resource


@pytest.fixture(scope="function")
async def add_many_test_resources(
    current_user_from_azure_token: CurrentUserFactory,
):
    """Generic fixture to add many test resources to the database."""

    async def _add_many_test_resources(
        crud,
        resources_data: List[dict[str, Any]],
        token_payload: Optional[dict[str, Any]] = None,
        parent_id: Optional[UUID] = None,
    ):
        """Adds multiple test resources using the provided CRUD class."""
        resources = []

        for resource_data in resources_data:
            current_user = await current_user_from_azure_token(token_payload)
            async with crud() as crud_instance:
                added_resource = await crud_instance.create(
                    resource_data,
                    current_user,
                    hierarchies=crud_instance.parent_hierarchies(parent_id),
                )
            resources.append(added_resource)

        resources = sorted(resources, key=lambda x: x.id)
        return resources

    yield _add_many_test_resources


# @pytest.fixture(scope="function")
# async def add_many_test_public_resources():
#     """Generic fixture to add many public test resources (no auth required)."""

#     async def _add_many_test_public_resources(
#         crud_class,
#         resources_data: list[dict],
#     ):
#         """Adds multiple public test resources using the provided CRUD class."""
#         resources = []

#         for resource_data in resources_data:
#             async with crud_class() as crud:
#                 # Public resources don't need current_user
#                 added_resource = await crud.create(resource_data)

#             resources.append(added_resource)

#         resources = sorted(resources, key=lambda x: x.id)
#         return resources

#     yield _add_many_test_public_resources
