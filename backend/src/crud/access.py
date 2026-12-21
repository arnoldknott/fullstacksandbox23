import logging
from datetime import datetime
from typing import (
    Any,
    Generic,
    List,
    Literal,
    Optional,
    Self,
    Type,
    TypedDict,
    TypeVar,
    cast,
)
from uuid import UUID

# from pprint import pprint
from fastapi import HTTPException
from sqlalchemy.orm import aliased

# from sqlalchemy import union_all
from sqlmodel import SQLModel, and_, col, delete, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from core.databases import get_async_session
from core.types import (
    Action,
    CurrentUserData,
    IdentityType,
    KebabCase,
    ResourceType,
)
from crud.transactions import finish_write, hierarchy_write
from models.access import (
    AccessLog,
    AccessLogCreate,
    AccessLogRead,
    AccessPolicy,
    AccessPolicyCreate,
    AccessPolicyDelete,
    AccessPolicyRead,
    AccessPolicyUpdate,
    AccessRequest,
    BaseHierarchy,
    BaseHierarchyCreate,
    BaseHierarchyUpdate,
    IdentifierTypeLink,
    IdentityHierarchy,
    IdentityHierarchyRead,
    IdentityHierarchyUpdate,
    ResourceHierarchy,
    ResourceHierarchyRead,
    ResourceHierarchyUpdate,
)

logger = logging.getLogger(__name__)

read = Action.read
connect = Action.connect
write = Action.write
own = Action.own


class EntityLogMetadata(TypedDict):
    creation_date: Optional[datetime]
    last_modified_date: Optional[datetime]


class EntityMutation(TypedDict):
    cursor: int
    entity_id: UUID
    kind: Literal["created", "updated", "deleted"]


async def get_types_by_id(
    session, ids: set[UUID]
) -> dict[UUID, ResourceType | IdentityType]:
    """Maps object IDs to their resource or identity types."""
    statement = select(IdentifierTypeLink.id, IdentifierTypeLink.type).where(
        col(IdentifierTypeLink.id).in_(ids)
    )
    response = await session.exec(statement)
    return dict(response.all())


class AccessPolicyCRUD:
    """CRUD for access control policies"""

    def __init__(self, session: Optional[AsyncSession] = None):
        """Initializes the CRUD for access control policies."""
        self.session = session
        self._owns_session = False if session else True

    async def __aenter__(self) -> Self:
        """Returns a database session."""
        if self.session is None:
            self.session = await get_async_session()
            self._owns_session = True
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Closes the database session."""
        if self._owns_session:
            session = cast(AsyncSession, self.session)
            await session.close()
            self.session = None
            self._owns_session = False

    def _session(self) -> AsyncSession:
        return cast(AsyncSession, self.session)

    async def _reject_public_file_write(
        self, resource_id: UUID, action: Action, public: bool
    ) -> None:
        if not public or action not in (Action.write, Action.own):
            return
        result = await self._session().exec(
            select(IdentifierTypeLink.type).where(
                IdentifierTypeLink.id == resource_id
            )
        )
        if result.one_or_none() == ResourceType.file.value:
            raise HTTPException(
                status_code=403,
                detail="Public write access is not allowed for Files.",
            )

    def __get_resource_inheritance_common_table_expression(
        self,
        base_resource_ids: Any,  # TBD: change this to List[UUID]?
    ) -> Any:
        """Checks if the resource inherits permissions from a parent resource"""
        ResourceHierarchyAlias = aliased(ResourceHierarchy)
        parent_id = cast(Any, ResourceHierarchy.parent_id)
        child_id = cast(Any, ResourceHierarchyAlias.child_id)
        alias_parent_id = cast(Any, ResourceHierarchyAlias.parent_id)
        inherit = cast(Any, ResourceHierarchyAlias.inherit)

        hierarchy_cte = (
            select(parent_id.label("resource_id"))
            .where(parent_id.in_(base_resource_ids))
            .cte(recursive=True)
        )

        hierarchy_cte = hierarchy_cte.union_all(
            select(child_id.label("resource_id")).where(
                alias_parent_id == hierarchy_cte.c.resource_id,
                inherit.is_(True),
            ),
        )

        return hierarchy_cte

    def __get_identity_inheritance_common_table_expression(
        self, base_identity_id: UUID
    ) -> Any:
        """Checks if the resource inherits permissions from a parent resource"""
        IdentityHierarchyAlias = aliased(IdentityHierarchy)
        child_id = cast(Any, IdentityHierarchy.child_id)
        alias_parent_id = cast(Any, IdentityHierarchyAlias.parent_id)
        alias_child_id = cast(Any, IdentityHierarchyAlias.child_id)
        inherit = cast(Any, IdentityHierarchyAlias.inherit)

        hierarchy_cte = (
            select(child_id.label("identity_id"))
            .where(child_id == base_identity_id)
            .cte(recursive=True)
        )

        hierarchy_cte = hierarchy_cte.union_all(
            select(alias_parent_id.label("identity_id")).where(
                alias_child_id == hierarchy_cte.c.identity_id,
                inherit.is_(True),
            ),
        )

        return hierarchy_cte

    def __always_allow(
        self,
        policy: AccessPolicyCreate,
        current_user: CurrentUserData,
    ):
        roles = current_user.azure_token_roles or []
        if "Admin" in roles:
            return True
        # users can always create access policy for their own user object:
        elif policy.resource_id == current_user.user_id:
            return True
        # users can always create read access policy for azure groups, they are member of:
        elif (
            current_user.azure_token_groups
            and policy.resource_id in current_user.azure_token_groups
            and policy.action == write
        ):
            return True
        else:
            # print("=== AccessPolicyCRUD.__always_allow - policy ===")
            # print(policy)
            # print("=== AccessPolicyCRUD.__always_allow - current_user ===")
            # print(current_user)
            return False

    def filters_allowed(
        self,
        statement: Any,
        action: "Action",
        model: Type[SQLModel] = AccessPolicy,
        current_user: Optional["CurrentUserData"] = None,
    ) -> Any:
        """Finds all resources of a certain type and action that the user has permission to access"""
        # TBD: implement this
        # ✔︎ find all public resources of the given type and action
        # ✔︎ find all resources of the given type and action that the user has permission to access
        # ✔︎ find all resources of the given type and action that the user has permission to access through resource inheritance
        # ✔︎ find all resources of the given type and action that the user has permission to access through group membership (identity inheritance)
        # ✔︎ find all resources of the given type and action that the user has permission to access through group membership (identity inheritance) and resource inheritance
        # ✔︎ find all resources of the given type and action that the user has permission to access through group membership (identity inheritance) and resource inheritance and public access
        # ✔︎ find all resources of the given type and action that the user has permission to access through group membership (identity inheritance) and resource inheritance and public access and admin override

        # Permission overrides:
        # own includes write and read
        # write includes read
        action_values: List[Action]
        if action == read:
            action_values = [own, write, connect, read]
        elif action == connect:
            action_values = [own, write, connect]
        elif action == write:
            action_values = [own, write]
        elif action == own:
            action_values = [own]
        else:
            # TBD: write test for this: if pydantic works on verifying action types,
            # a 422 or type error should be raised before this line!
            logger.error("Invalid action provided.")
            raise HTTPException(status_code=400, detail="Bad request: invalid action.")

        # TBD: for inheritance:
        # - wherever resource_id is used, it needs to check inheritance from Resource hierarchy recursively (self-join) until no parent found any more
        # - wherever identity_id is used, it needs to check inheritance from Identity hierarchy recursively (self-join) until no parent found any more
        # get all parent resource id's, that the resource inherits from
        # get all parent identity id's, that the identity inherits from
        # How do all the actions get into play - do I really need to check all possible combinations for the required action?

        model_columns = cast(Any, model)
        policy_action = cast(Any, AccessPolicy.action)
        policy_identity_id = cast(Any, AccessPolicy.identity_id)
        # only public resources can be accessed without a user:
        if not current_user:
            # TBD: refactor into using resource hierarchy and access policy also for public resources!
            # The only thing, that is different here is, that
            # - there is no identity_id to check and
            # - public must be set to true
            subquery = (
                select(AccessPolicy.resource_id)
                .where(policy_action.in_(action_values))
                .where(AccessPolicy.public)
            )
            if (model == AccessPolicy) or (model == AccessLog):
                statement = statement.where(model_columns.resource_id.in_(subquery))
            else:
                statement = statement.where(model_columns.id.in_(subquery))
            # TBD: avoid a return in the the middle of the function!
            return statement
        # Admins can access everything:
        elif (
            current_user.azure_token_roles and "Admin" in current_user.azure_token_roles
        ):
            # TBD: avoid a return in the the middle of the function!
            return statement
        # Users can access the resources, they have permission for including public resources:
        else:
            # Create the common table expression (CTE) for the identity hierarchy
            identity_hierarchy_cte = (
                self.__get_identity_inheritance_common_table_expression(
                    current_user.user_id
                )
            )

            # Base resources for access check
            base_resource_ids = select(AccessPolicy.resource_id).where(
                policy_action.in_(action_values),
                or_(
                    policy_identity_id.in_(
                        select(identity_hierarchy_cte.c.identity_id)
                    ),
                    policy_identity_id == current_user.user_id,
                    AccessPolicy.public,
                ),
            )

            # Create the common table expression (CTE) for the resource hierarchy
            resource_hierarchy_cte = (
                self.__get_resource_inheritance_common_table_expression(
                    base_resource_ids
                )
            )

        if (model == AccessPolicy) or (model == AccessLog):
            statement = statement.where(
                or_(
                    # TBD: both should be returned in the new function "__get_accessible_resource_ids"
                    model_columns.resource_id.in_(
                        select(resource_hierarchy_cte.c.resource_id)
                    ),  # all inherited resources
                    model_columns.resource_id.in_(
                        # subquery
                        base_resource_ids
                    ),  # all resources with direct access
                )
            )
        else:
            statement = statement.where(
                or_(
                    model_columns.id.in_(
                        select(resource_hierarchy_cte.c.resource_id)
                    ),  # all inherited resources
                    model_columns.id.in_(
                        # subquery
                        base_resource_ids
                    ),  # all resources with direct access
                )
            )

        return statement

    async def read_access_rights(
        self,
        entity_ids: List[UUID],
        model: Type[SQLModel],
        current_user: Optional[CurrentUserData] = None,
    ) -> dict[UUID, Action]:
        """Reads the highest effective access right for each requested entity."""
        remaining_ids = set(entity_ids)
        access_rights: dict[UUID, Action] = {}
        model_columns = cast(Any, model)

        for action in (Action.own, Action.write, Action.connect, Action.read):
            if not remaining_ids:
                break
            statement = select(model_columns.id).where(
                model_columns.id.in_(remaining_ids)
            )
            statement = self.filters_allowed(
                statement=statement,
                action=action,
                model=model,
                current_user=current_user,
            )
            response = await self._session().exec(statement)
            allowed_ids = set(response.all())
            access_rights.update({entity_id: action for entity_id in allowed_ids})
            remaining_ids.difference_update(allowed_ids)

        return access_rights

    async def allows(
        self,
        access_request: AccessRequest,
    ) -> bool:
        """Checks if the user has permission including inheritance to perform the action on the resource"""
        resource_id = access_request.resource_id
        action = access_request.action
        current_user = access_request.current_user

        # Necessary as otherwise an empty database could never get data into it.
        if (
            current_user
            and current_user.azure_token_roles
            and "Admin" in current_user.azure_token_roles
        ):
            return True

        try:
            session = self._session()
            required_action = cast(Action, action)
            query = select(AccessPolicy)
            if resource_id:
                query = query.where(
                    AccessPolicy.resource_id == resource_id,
                )

            query = self.filters_allowed(
                query, required_action, current_user=current_user
            )

            # TBD: refactor for correct session handling!
            # async with self:
            # Only one policy per resource - action - identity combination is allowed!
            response = await session.exec(query)
            results = response.all()

            for result in results:
                if result.resource_id == resource_id:
                    return True
        except Exception as e:
            logger.error(f"Error in allowing policy: {e}")
            raise HTTPException(status_code=403, detail="Forbidden.")

        return False

    async def check_access(
        self,
        resource_id: UUID,
        current_user: Optional[CurrentUserData] = None,
    ) -> Action | None:
        """Checks the access level of the user to the resource."""
        try:
            if await self.allows(
                AccessRequest(
                    resource_id=resource_id,
                    action=Action.own,
                    current_user=current_user,
                )
            ):
                return Action.own
            elif await self.allows(
                AccessRequest(
                    resource_id=resource_id,
                    action=Action.write,
                    current_user=current_user,
                )
            ):
                return Action.write
            elif await self.allows(
                AccessRequest(
                    resource_id=resource_id,
                    action=Action.connect,
                    current_user=current_user,
                )
            ):
                return Action.connect
            elif await self.allows(
                AccessRequest(
                    resource_id=resource_id,
                    action=Action.read,
                    current_user=current_user,
                )
            ):
                return Action.read
            else:
                return None

        except Exception as e:
            logger.error(f"Error in checking access to policy: {e}")
            raise HTTPException(status_code=403, detail="Forbidden.")

    async def create(
        self,
        policy: AccessPolicyCreate,
        current_user: Optional[CurrentUserData] = None,
        allow_override: bool = False,
        *args,
    ) -> AccessPolicyRead:
        """Creates a new access control policy.

        Args:
            policy: The access policy to create
            current_user: The user creating the policy (optional if allow_override=True)
            allow_override: If True, bypasses all authorization checks

        Raises:
            HTTPException(403): If authorization checks fail
            HTTPException(409): If policy already exists
        """
        # Note: the current_user is the one who creates the policy for the identity_id in the policy!
        try:
            session = self._session()
            policy = AccessPolicy.model_validate(policy)

            # Handle authorization
            if allow_override:
                # When overriding without authentication, only public policies allowed
                if not current_user and not policy.public:
                    raise HTTPException(status_code=403, detail="Forbidden.")
                # Skip all authorization checks
                pass
            elif not current_user:
                # current_user required when not overriding
                raise HTTPException(status_code=403, detail="Forbidden.")
            elif self.__always_allow(policy, current_user):
                # User has inherent permission (admin, own resource, group member)
                pass
            else:
                # Check explicit access via read
                response = await self.read(
                    current_user=current_user,
                    resource_id=policy.resource_id,
                    action=Action.own,
                )
                if not response:
                    raise HTTPException(
                        status_code=404, detail="Access policy not found."
                    )

            await self._reject_public_file_write(
                policy.resource_id, policy.action, policy.public
            )
            session.add(policy)
            await finish_write(session)
            # TBD: consider gathering all the commits in one transaction:
            # if self._owns_session:
            #     await self.session.commit()
            # else:
            #     await self.session.flush()
            await session.refresh(policy)
            return cast(AccessPolicyRead, policy)
        except Exception as err:
            session = self._session()
            await session.rollback()
            if "duplicate key value violates unique constraint" in str(err):
                raise HTTPException(
                    status_code=409,
                    detail="Access policy for identity and resource already exists. Update instead of create.",
                )
            else:
                logger.error(f"Error in creating policy: {err}")
                print(err)
                raise HTTPException(status_code=403, detail="Forbidden.")

    async def read(
        self,
        # Who is requesting the policies?
        current_user: Optional["CurrentUserData"] = None,
        # What policy is requested? (The identity can be another user!)
        # For example look at who else has access to the resource with resource_id?
        # Or what resources has another user with identity_id access to?
        # and what actions for the above?
        identity_id: Optional[UUID] = None,
        identity_type: Optional[IdentityType] = None,
        resource_id: Optional[UUID] = None,
        resource_type: Optional[ResourceType] = None,
        action: Optional[Action] = None,
        public: Optional[bool] = None,
    ) -> List[AccessPolicyRead]:
        """Reads access control policies based on the provided parameters."""

        try:
            session = self._session()
            query = select(AccessPolicy)
            query = self.filters_allowed(query, own, current_user=current_user)

            # TBD: write tests for admin case?
            # for admin access, resource_id and action can be None!

            if identity_id is not None:
                query = query.where(AccessPolicy.identity_id == identity_id)
            if identity_type is not None:
                query = query.join(
                    IdentifierTypeLink,
                    IdentifierTypeLink.id == AccessPolicy.resource_id,
                    # note: the queried identity is a the resource_id in the AccessRequest!
                ).where(IdentifierTypeLink.type == identity_type)
            if resource_id is not None:
                query = query.where(AccessPolicy.resource_id == resource_id)
            if resource_type is not None:
                query = query.join(
                    IdentifierTypeLink,
                    IdentifierTypeLink.id == AccessPolicy.resource_id,
                ).where(IdentifierTypeLink.type == resource_type)
            if action is not None:
                query = query.where(AccessPolicy.action == action)
            if public is True:
                query = query.where(AccessPolicy.public)

            response = await session.exec(query)
            results = response.all()

            if not results:
                return []

            return results
        except Exception as e:
            logger.error(f"Error in reading policy: {e}")
            raise HTTPException(status_code=404, detail="Access policy not found.")

    async def read_access_policies_by_resource_id(
        self,
        current_user: Optional[CurrentUserData],
        resource_id: UUID,
    ) -> List[AccessPolicyRead]:
        """Returns all access policies by resource id."""
        try:
            access_policies = await self.read(current_user, resource_id=resource_id)
            return access_policies
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access policies not found.")

    async def read_access_policies_by_resource_type(
        self,
        current_user: Optional[CurrentUserData],
        resource_type: ResourceType,
    ) -> List[AccessPolicyRead]:
        """Returns all access policies by resource type."""
        try:
            access_policies = await self.read(current_user, resource_type=resource_type)
            return access_policies
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access policies not found.")

    async def read_access_policies_for_identity(
        self,
        current_user: Optional[CurrentUserData],
        identity_id: UUID,
    ) -> List[AccessPolicyRead]:
        """Returns a User with linked Groups from the database."""
        try:
            access_policies = await self.read(current_user, identity_id=identity_id)
            return access_policies
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access policies not found.")

    async def read_access_policies_by_identity_type(
        self,
        current_user: Optional[CurrentUserData],
        identity_type: IdentityType,
    ) -> List[AccessPolicyRead]:
        """Returns all access policies by identity type."""
        try:
            access_policies = await self.read(current_user, identity_type=identity_type)
            return access_policies
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access policies not found.")

    async def read_entity_type_by_id(
        self,
        current_user: Optional[CurrentUserData],
        id: UUID,
    ) -> Optional[ResourceType | IdentityType]:
        """Returns the type of an entity (resource or identity) by its id."""
        try:
            session = self._session()
            statement = select(IdentifierTypeLink.type).where(
                IdentifierTypeLink.id == id
            )
            statement = self.filters_allowed(
                statement, read, model=IdentifierTypeLink, current_user=current_user
            )
            response = await session.exec(statement)
            result = response.unique().one()
            return result
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Entity not found.")

    # strictly not fulfilling REST principles for PUT operations, as the id of the access policy changes.
    # TBD: refactor this to keep the id of the access policy.
    async def update(
        self,
        current_user: Optional["CurrentUserData"],
        access_policy: AccessPolicyUpdate,
    ) -> AccessPolicyRead:
        """Deletes an existing policy if exists already and creates a new access control policy."""

        try:
            session = self._session()
            # TBD: add business logic: can last owner delete it's owner rights?
            # => no, there needs to be another owner left, so last downgrade from owner should not be accepted.
            updated_policy = None
            # Creates a new policy if action not provided but new_action is provided.
            if not hasattr(access_policy, "action"):
                query = select(AccessPolicy).where(
                    AccessPolicy.resource_id == access_policy.resource_id
                )
                query = self.filters_allowed(query, own, current_user=current_user)
                access_check_response = await session.exec(query)
                current_access_policy = access_check_response.unique().all()
                if not current_access_policy:
                    logger.info("Access policy not found for update.")
                    raise HTTPException(
                        status_code=404, detail="Access policy not found."
                    )
                new_policy = AccessPolicyCreate(
                    resource_id=access_policy.resource_id,
                    identity_id=access_policy.identity_id,
                    action=access_policy.new_action,
                    public=access_policy.public,
                )
                updated_policy = await self.create(new_policy, current_user)
            else:
                old_policy = AccessPolicy(
                    resource_id=access_policy.resource_id,
                    identity_id=access_policy.identity_id,
                    action=cast(Action, access_policy.action),
                    public=access_policy.public,
                )
                query = select(AccessPolicy).where(
                    AccessPolicy.resource_id == old_policy.resource_id,
                    AccessPolicy.identity_id == old_policy.identity_id,
                    AccessPolicy.action == old_policy.action,
                    AccessPolicy.public == old_policy.public,
                )
                query = self.filters_allowed(query, own, current_user=current_user)
                access_check_response = await session.exec(query)
                current_access_policy = access_check_response.unique().one()
                if not current_access_policy:
                    logger.info("Access policy not found for update.")
                    raise HTTPException(
                        status_code=404, detail="Access policy not found."
                    )

                await self._reject_public_file_write(
                    access_policy.resource_id,
                    access_policy.new_action,
                    access_policy.public,
                )
                await self.delete(
                    current_user, AccessPolicyDelete.model_validate(old_policy)
                )
                new_policy = AccessPolicy(
                    id=current_access_policy.id,  # keep the id of the old policy
                    resource_id=access_policy.resource_id,
                    identity_id=access_policy.identity_id,
                    action=access_policy.new_action,
                    public=access_policy.public,
                )
                session.add(new_policy)
                await finish_write(session)
                # TBD: consider gathering all the commits in one transaction:
                # if self._owns_session:
                #     await self.session.commit()
                # else:
                #     await self.session.flush()
                await session.refresh(new_policy)
                updated_policy = cast(AccessPolicyRead, new_policy)
            return cast(AccessPolicyRead, updated_policy)

        except Exception as e:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in updating policy: {e}")
            raise HTTPException(status_code=404, detail="Access policy not found.")

    # TBD: enable delete all policies for a resource / for an identity
    async def delete(
        self,
        current_user: Optional["CurrentUserData"],
        access_policy: AccessPolicyDelete,
    ) -> int:
        """Deletes an access control policy."""

        try:
            session = self._session()
            resource_id, identity_id, action, public = (
                access_policy.resource_id,
                access_policy.identity_id,
                access_policy.action,
                access_policy.public,
            )

            # # This where is extremely important to only delete the requested policy!
            # TBD: write tests, where one or more of those parameters are None/not provided!
            statement = delete(AccessPolicy)
            statement = self.filters_allowed(statement, own, current_user=current_user)
            if resource_id:
                statement = statement.where(AccessPolicy.resource_id == resource_id)
            if identity_id:
                statement = statement.where(AccessPolicy.identity_id == identity_id)
            if action:
                statement = statement.where(AccessPolicy.action == action)
            # TBD: check here if identity_id is not None and public is not None: either one needs to be left!
            # or create a AccessPolicyDelete model, that has all fields optional,
            # but uses the same validation as AccessPolicyCreate
            if public is not None:
                statement = statement.where(AccessPolicy.public == public)

            # TBD: at least one owner needs to be left!

            response = await session.exec(statement)

            await finish_write(session)

            return response.rowcount

        except Exception as e:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in deleting policy: {e}")
            raise HTTPException(status_code=404, detail="Access policy not found.")


class AccessLoggingCRUD:
    """Logging access attempts to database."""

    def __init__(self, session: Optional[AsyncSession] = None):
        self.session = session
        self._owns_session = False if session else True
        self.policy_crud = (
            AccessPolicyCRUD(session=self.session) if session else AccessPolicyCRUD()
        )

    async def __aenter__(self) -> Self:
        """Returns a database session."""
        if self.session is None:
            self.session = await get_async_session()
            self.policy_crud = AccessPolicyCRUD(session=self.session)
            self._owns_session = True
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Closes the database session."""
        if self._owns_session:
            session = cast(AsyncSession, self.session)
            await session.close()
            self.session = None
            self._owns_session = False

    def _session(self) -> AsyncSession:
        return cast(AsyncSession, self.session)

    @staticmethod
    def creation_date_expression(entity_id_column: Any) -> Any:
        """Returns a scalar expression for an entity's creation date."""
        return (
            select(func.min(AccessLog.time))
            .where(
                AccessLog.resource_id == entity_id_column,
                AccessLog.action == Action.own,
                AccessLog.status_code == 201,
            )
            .correlate_except(AccessLog)
            .scalar_subquery()
        )

    @staticmethod
    def last_modified_date_expression(entity_id_column: Any) -> Any:
        """Returns the latest successful write date, falling back to creation."""
        action_column = cast(Any, AccessLog.action)
        status_code_column = cast(Any, AccessLog.status_code)
        creation_date = func.min(AccessLog.time).filter(
            action_column == Action.own,
            status_code_column == 201,
        )
        last_write_date = func.max(AccessLog.time).filter(
            action_column == Action.write,
            status_code_column == 200,
        )
        return (
            select(func.coalesce(last_write_date, creation_date))
            .where(
                AccessLog.resource_id == entity_id_column,
                or_(
                    and_(action_column == Action.own, status_code_column == 201),
                    and_(action_column == Action.write, status_code_column == 200),
                ),
            )
            .correlate_except(AccessLog)
            .scalar_subquery()
        )

    async def read_cursor(self) -> int:
        """Returns the latest access-log identifier for snapshot handoff."""
        response = await self._session().exec(select(func.max(AccessLog.id)))
        return response.one() or 0

    async def read_entity_mutations_after(
        self,
        cursor: int,
        entity_type: ResourceType | IdentityType,
    ) -> List[EntityMutation]:
        """Returns each entity's latest successful mutation after a cursor."""
        log_id = cast(Any, AccessLog.id)
        action = cast(Any, AccessLog.action)
        status_code = cast(Any, AccessLog.status_code)
        statement = (
            select(
                AccessLog.id,
                AccessLog.resource_id,
                AccessLog.action,
                AccessLog.status_code,
            )
            .join(
                IdentifierTypeLink,
                col(IdentifierTypeLink.id) == col(AccessLog.resource_id),
            )
            .where(
                log_id > cursor,
                IdentifierTypeLink.type == entity_type.value,
                or_(
                    and_(action == Action.own, status_code == 201),
                    and_(action == Action.write, status_code == 200),
                    and_(action == Action.own, status_code == 200),
                ),
            )
            .order_by(log_id.asc())
        )
        response = await self._session().exec(statement)
        latest_mutations: dict[UUID, EntityMutation] = {}
        for (
            mutation_cursor,
            entity_id,
            mutation_action,
            mutation_status,
        ) in response.all():
            mutation_kind: Literal["created", "updated", "deleted"]
            if mutation_action == Action.own and mutation_status == 201:
                mutation_kind = "created"
            elif mutation_action == Action.write:
                mutation_kind = "updated"
            else:
                mutation_kind = "deleted"
            mutation: EntityMutation = {
                "cursor": cast(int, mutation_cursor),
                "entity_id": cast(UUID, entity_id),
                "kind": mutation_kind,
            }
            latest_mutations[mutation["entity_id"]] = mutation
        return sorted(
            latest_mutations.values(), key=lambda mutation: mutation["cursor"]
        )

    async def read_entity_metadata(
        self, entity_ids: List[UUID]
    ) -> dict[UUID, EntityLogMetadata]:
        """Reads creation and last-modified dates for entities in one query."""
        if not entity_ids:
            return {}

        resource_id_column = cast(Any, AccessLog.resource_id)
        action_column = cast(Any, AccessLog.action)
        status_code_column = cast(Any, AccessLog.status_code)
        creation_date = func.min(AccessLog.time).filter(
            action_column == Action.own,
            status_code_column == 201,
        )
        last_write_date = func.max(AccessLog.time).filter(
            action_column == Action.write,
            status_code_column == 200,
        )
        statement = (
            select(
                AccessLog.resource_id,
                creation_date.label("creation_date"),
                func.coalesce(last_write_date, creation_date).label(
                    "last_modified_date"
                ),
            )
            .where(
                resource_id_column.in_(entity_ids),
                or_(
                    and_(
                        action_column == Action.own,
                        status_code_column == 201,
                    ),
                    and_(
                        action_column == Action.write,
                        status_code_column == 200,
                    ),
                ),
            )
            .group_by(resource_id_column)
        )
        response = await self._session().exec(statement)
        results = response.all()
        return {
            entity_id: {
                "creation_date": entity_creation_date,
                "last_modified_date": last_modified_date,
            }
            for entity_id, entity_creation_date, last_modified_date in results
        }

    async def create(self, access_log: AccessLogCreate) -> AccessLog:
        """Creates an access log entry."""
        try:
            session = self._session()
            access_log = AccessLog.model_validate(access_log)
            session.add(access_log)
            await finish_write(session)
            # TBD: consider gathering all the commits in one transaction:
            # if self._owns_session:
            #     await self.session.commit()
            # else:
            #     await self.session.flush()
            await session.refresh(access_log)

            # print("=== AccessLoggingCRUD.create - access_log ===")
            # pprint(access_log)

            return access_log
        except Exception as e:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in creating log: {e}")
            raise HTTPException(status_code=400, detail="Bad request: logging failed.")

    async def create_many(self, access_logs: List[AccessLogCreate]) -> List[AccessLog]:
        """Creates multiple access log entries in one transaction."""
        if access_logs:
            try:
                session = self._session()
                database_logs = [AccessLog.model_validate(log) for log in access_logs]
                session.add_all(database_logs)
                await finish_write(session)
                return database_logs
            except Exception as e:
                session = self._session()
                await session.rollback()
                logger.error(f"Error in creating logs: {e}")
                raise HTTPException(
                    status_code=400, detail="Bad request: logging failed."
                )
        else:
            return []

    async def read(
        self,
        current_user: Optional["CurrentUserData"] = None,
        resource_id: Optional[UUID] = None,
        identity_id: Optional[UUID] = None,
        action: Optional[Action] = None,
        ascending_order_by: Optional[Any] = None,
        descending_order_by: Optional[Any] = None,
        limit: Optional[int] = None,
        status_code: Optional[int | None] = 200,
        required_action: Action = Action.own,
    ) -> List[AccessLogRead]:
        """Reads access logs based on the provided parameters."""
        try:
            session = self._session()
            statement = select(AccessLog)
            # statement = self.policy_crud.filters_allowed(
            policy_crud = AccessPolicyCRUD(session=session)
            statement = policy_crud.filters_allowed(
                statement, required_action, AccessLog, current_user
            )
            if resource_id:
                statement = statement.where(AccessLog.resource_id == resource_id)
            if identity_id:
                statement = statement.where(AccessLog.identity_id == identity_id)
            if action:
                statement = statement.where(AccessLog.action == action)
            if status_code:
                statement = statement.where(AccessLog.status_code == status_code)
            if ascending_order_by:
                statement = statement.order_by(ascending_order_by.asc())
            if descending_order_by:
                statement = statement.order_by(descending_order_by.desc())
            if limit:
                statement = statement.limit(limit)

            response = await session.exec(statement)
            results = response.all()

            if not results:
                return []

            return results
        except Exception as e:
            logger.error(f"Error in reading log: {e}")
            raise HTTPException(status_code=404, detail="Access logs not found.")

    async def read_access_logs_by_resource_id_and_identity_id(
        self,
        current_user: CurrentUserData,
        resource_id: Optional[UUID] = None,
        identity_id: Optional[UUID] = None,
    ) -> List[AccessLogRead]:
        """Returns all access logs by resource id."""
        try:
            access_logs = await self.read(
                current_user,
                resource_id=resource_id,
                identity_id=identity_id,
                status_code=None,
            )
            return access_logs
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access logs not found.")

    async def read_resource_created_at(
        self,
        resource_id: UUID,
        current_user: Optional["CurrentUserData"] = None,
    ) -> datetime:
        """Reads the first access log with action "Own" for a resource id - corresponds to create."""
        try:
            first_owner_entry = await self.read(
                current_user,
                resource_id,
                status_code=201,
                action=Action.own,
                ascending_order_by=AccessLog.time,
                limit=1,
                required_action=Action.read,
            )
            return first_owner_entry[0].time
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access logs not found.")

    async def read_resource_last_accessed_at(
        self,
        resource_id: UUID,
        action: Action = Action.own,
        current_user: Optional["CurrentUserData"] = None,
    ) -> AccessLogRead:
        """Reads the last access log for a resource id."""
        try:
            last_accessed_entry = await self.read(
                current_user,
                resource_id,
                descending_order_by=AccessLog.time,
                limit=1,
                status_code=None,
                required_action=action,
            )
            return last_accessed_entry[0]
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access logs not found.")

    async def read_resource_last_modified_at(
        self,
        resource_id: UUID,
        current_user: Optional["CurrentUserData"] = None,
    ) -> datetime:
        """Reads the last modification (or creation) date for a resource id."""
        try:
            last_write_log = await self.read(
                current_user,
                resource_id,
                status_code=200,
                action=Action.write,
                descending_order_by=AccessLog.time,
                limit=1,
                required_action=Action.read,
            )
            if last_write_log:
                last_write_date = last_write_log[0].time
            else:
                last_write_date = await self.read_resource_created_at(
                    resource_id=resource_id, current_user=current_user
                )
            return last_write_date
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access logs not found.")

    async def read_resource_access_count(
        self,
        resource_id: UUID,
        current_user: Optional["CurrentUserData"] = None,
    ):
        """Reads the number of access logs for a resource id."""
        try:
            access_count = await self.read(
                current_user, resource_id, required_action=Action.read, status_code=None
            )
            if len(access_count) == 0:
                print(
                    "=== AccessLoggingCRUD.read_resource_access_count - no access logs found ==="
                )
                raise HTTPException(status_code=404, detail="Access logs not found.")
            return len(access_count)
        except Exception as err:
            logging.error(err)
            raise HTTPException(status_code=404, detail="Access logs not found.")


BaseHierarchyModel = TypeVar("BaseHierarchyModel", bound=SQLModel)
BaseHierarchyModelCreate = TypeVar("BaseHierarchyModelCreate", bound=SQLModel)
BaseHierarchyModelRead = TypeVar("BaseHierarchyModelRead", bound=SQLModel)
BaseHierarchyModelUpdate = TypeVar("BaseHierarchyModelUpdate", bound=SQLModel)


class BaseHierarchyCRUD(
    Generic[
        BaseHierarchyModel,
        BaseHierarchyModelCreate,
        BaseHierarchyModelRead,
        BaseHierarchyModelUpdate,
    ]
):
    """Base CRUD for hierarchies."""

    def __init__(
        self,
        hierarchy: Type[BaseHierarchy],
        base_model: Type[BaseHierarchyModel],
        read_model: Type[BaseHierarchyModelRead],
        session: Optional[AsyncSession] = None,
    ):
        self.session = session
        self._owns_session = False if session else True
        self.hierarchy = hierarchy
        self.model = base_model
        self.read_model = read_model
        self.policy_crud = (
            AccessPolicyCRUD(session=session) if session else AccessPolicyCRUD()
        )

    async def __aenter__(self) -> Self:
        """Returns a database session."""
        if self.session is None:
            self.session = await get_async_session()
            self.policy_crud = AccessPolicyCRUD(session=self.session)
            self._owns_session = True
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Closes the database session."""
        if self._owns_session:
            session = cast(AsyncSession, self.session)
            await session.close()
            self.session = None
            self._owns_session = False

    def _session(self) -> AsyncSession:
        return cast(AsyncSession, self.session)

    async def _log_relationship_changes(
        self, current_user: Optional[CurrentUserData], identifiers: set[UUID]
    ) -> None:
        if not identifiers:
            return
        if self.hierarchy is ResourceHierarchy:
            types = [
                ResourceType.presentation.value,
                ResourceType.text.value,
                ResourceType.link.value,
                ResourceType.number.value,
                ResourceType.file.value,
            ]
        elif self.hierarchy is IdentityHierarchy:
            types = [IdentityType.group.value]
        else:
            return
        affected = (
            await self._session().exec(
                select(IdentifierTypeLink.id).where(
                    col(IdentifierTypeLink.id).in_(identifiers),
                    col(IdentifierTypeLink.type).in_(types),
                )
            )
        ).all()
        await AccessLoggingCRUD(session=self._session()).create_many(
            [
                AccessLogCreate(
                    resource_id=identifier,
                    identity_id=current_user.user_id if current_user else None,
                    action=Action.write,
                    status_code=200,
                )
                for identifier in affected
            ]
        )

    async def _check_cycle(self, parent_id: UUID, child_id: UUID) -> None:
        """Reject structural cycles without filtering the graph by permissions."""
        if parent_id == child_id:
            raise HTTPException(status_code=409, detail="Hierarchy cycle detected.")

        model = cast(type[ResourceHierarchy] | type[IdentityHierarchy], self.model)
        parent_column = col(model.parent_id)
        child_column = col(model.child_id)
        descendants = (
            select(child_column.label("id"))
            .where(parent_column == child_id)
            .cte("hierarchy_descendants", recursive=True)
        )
        # UNION deduplicates visited identifiers even if stored data contains cycles.
        descendants = descendants.union(
            select(child_column.label("id")).where(parent_column == descendants.c.id)
        )
        result = await self._session().exec(
            select(descendants.c.id).where(descendants.c.id == parent_id).limit(1)
        )
        if result.first() is not None:
            raise HTTPException(status_code=409, detail="Hierarchy cycle detected.")

    @hierarchy_write
    async def create(
        self,
        current_user: CurrentUserData,
        parent_id: UUID,
        # child_type: ResourceType | IdentityType,
        child_id: UUID,
        inherit: Optional[bool] = False,
        label: Optional[str] = None,
    ) -> BaseHierarchyModelRead:
        """Checks access and type matching and potentially creates parent-child relationship."""
        try:
            session = self._session()
            child_access_request = AccessRequest(
                resource_id=child_id,
                action=Action.own,
                current_user=current_user,
            )
            if not await self.policy_crud.allows(child_access_request):
                raise HTTPException(status_code=403, detail="Forbidden.")

            # get parent type and check access to parent resource:
            statement = select(IdentifierTypeLink.type)
            # only selects, the IdentifierTypeLinks, that the user has at least connect access to.
            statement = self.policy_crud.filters_allowed(
                statement, Action.connect, IdentifierTypeLink, current_user
            )
            statement = statement.where(IdentifierTypeLink.id == parent_id)
            result = await session.exec(statement)
            parent_type = result.one()

            # Get child type and check if it is allowed for the parent type:
            child_type = (await get_types_by_id(session, {child_id}))[child_id]
            allowed_children = self.hierarchy.get_allowed_children_types(parent_type)

            # Create hierarchy relation
            if child_type in allowed_children:
                await self._check_cycle(parent_id, child_id)
                await self._check_label(parent_id, child_id, label)
                relation = self.model(
                    parent_id=parent_id,
                    child_id=child_id,
                    inherit=inherit,
                    label=label,
                )
                if isinstance(relation, ResourceHierarchy):
                    maximum = await session.exec(
                        select(func.max(ResourceHierarchy.order)).where(
                            ResourceHierarchy.parent_id == parent_id
                        )
                    )
                    relation.order = (maximum.one() or 0) + 1
                relation = self.model.model_validate(relation)
                session.add(relation)
                await finish_write(session)
                await self._log_relationship_changes(
                    current_user, {parent_id, child_id}
                )
                # TBD: consider gathering all the commits in one transaction:
                # if self._owns_session:
                #     await self.session.commit()
                # else:
                #     await self.session.flush()
                await session.refresh(relation)
                return cast(BaseHierarchyModelRead, relation)
            else:
                logger.error("Bad request: child type not allowed for parent.")
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden.",
                )
        except HTTPException as err:
            await self._session().rollback()
            logger.error("Error in creating hierarchy: %s", err)
            raise
        except Exception as err:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in creating hierarchy: {err}")
            raise HTTPException(status_code=403, detail="Forbidden.")

    async def _check_label(self, parent_id: UUID, child_id: UUID, label: Optional[str]):
        if label is None:
            return
        from pydantic import TypeAdapter, ValidationError

        try:
            TypeAdapter(KebabCase).validate_python(label)
        except ValidationError as error:
            raise HTTPException(
                status_code=422, detail="Invalid relationship label."
            ) from error
        child_type = (await get_types_by_id(self._session(), {child_id}))[child_id]
        model = cast(type[ResourceHierarchy] | type[IdentityHierarchy], self.model)
        statement = (
            select(model.child_id)
            .join(
                IdentifierTypeLink,
                col(IdentifierTypeLink.id) == col(model.child_id),
            )
            .where(
                model.parent_id == parent_id,
                model.child_id != child_id,
                model.label == label,
                IdentifierTypeLink.type == child_type,
            )
        )
        if (await self._session().exec(statement)).first() is not None:
            raise HTTPException(
                status_code=409, detail="Relationship label already exists."
            )

    # TBD: consider exposing as endpoint and/or sock.io event?
    # Currently not absolutely necesary,
    # as all children get transferred in the read event of a parent resource
    async def read(
        self,
        current_user: Optional[CurrentUserData] = None,
        parent_id: Optional[UUID] = None,
        child_id: Optional[UUID] = None,
    ) -> List[BaseHierarchyModelRead]:
        """Reads all parent-child relationships."""
        try:
            session = self._session()
            model = cast(Any, self.model)
            if parent_id is None and child_id is None:
                raise HTTPException(
                    status_code=400, detail="Bad request: no id provided."
                )

            identifier_type_link_parent = aliased(IdentifierTypeLink)
            identifier_type_link_child = aliased(IdentifierTypeLink)
            # TBD: is a condition required if only parent_id or child_id is provided?
            statement = (
                select(self.model)
                .join(
                    identifier_type_link_parent,
                    identifier_type_link_parent.id == model.parent_id,
                )
                .join(
                    identifier_type_link_child,
                    identifier_type_link_child.id == model.child_id,
                )
            )
            statement = self.policy_crud.filters_allowed(
                statement, Action.read, identifier_type_link_parent, current_user
            )
            statement = self.policy_crud.filters_allowed(
                statement, Action.read, identifier_type_link_child, current_user
            )
            if parent_id:
                statement = statement.where(model.parent_id == parent_id)
            if child_id:
                statement = statement.where(model.child_id == child_id)

            response = await session.exec(statement)
            results = response.all()

            if not results:
                return []

            relations = [self.read_model.model_validate(result) for result in results]

            return relations
        except Exception as err:
            logger.error(f"Error in reading hierarchy: {err}")
            raise HTTPException(status_code=404, detail="Hierarchy not found.")

    async def read_descendant_ids(self, parent_id: UUID) -> set[UUID]:
        """Return structural descendants; callers must apply resource access filters."""
        model = cast(Any, self.model)
        parent_column = col(model.parent_id)
        child_column = col(model.child_id)
        descendants = (
            select(child_column.label("id"))
            .where(parent_column == parent_id)
            .cte(recursive=True)
        )
        descendants = descendants.union(
            select(child_column.label("id")).where(parent_column == descendants.c.id)
        )
        response = await self._session().exec(select(descendants.c.id))
        return set(response.all())

    async def read_ancestor_ids(self, child_id: UUID) -> set[UUID]:
        """Return structural ancestors without applying resource access filters."""
        model = cast(Any, self.model)
        parent_column = col(model.parent_id)
        child_column = col(model.child_id)
        ancestors = (
            select(parent_column.label("id"))
            .where(child_column == child_id)
            .cte(recursive=True)
        )
        ancestors = ancestors.union(
            select(parent_column.label("id")).where(child_column == ancestors.c.id)
        )
        response = await self._session().exec(select(ancestors.c.id))
        return set(response.all())

    async def read_subtree_relationships(
        self, root_id: UUID, descendant_ids: set[UUID]
    ) -> list[BaseHierarchyModelRead]:
        """Return structural edges inside a tree without resource access filters."""
        if not descendant_ids:
            return []
        model = cast(Any, self.model)
        statement = select(self.model).where(
            model.parent_id.in_({root_id, *descendant_ids}),
            model.child_id.in_(descendant_ids),
        )
        response = await self._session().exec(statement)
        return [self.read_model.model_validate(relation) for relation in response.all()]

    async def read_tree_relationships(
        self,
        current_user: Optional[CurrentUserData],
        root_id: UUID,
        descendant_ids: set[UUID],
    ) -> list[BaseHierarchyModelRead]:
        """Read accessible edges internal to a structural descendant tree."""
        if not descendant_ids:
            return []
        model = cast(Any, self.model)
        parent_identifier = aliased(IdentifierTypeLink)
        child_identifier = aliased(IdentifierTypeLink)
        statement = (
            select(self.model)
            .join(parent_identifier, parent_identifier.id == model.parent_id)
            .join(child_identifier, child_identifier.id == model.child_id)
            .where(
                model.parent_id.in_({root_id, *descendant_ids}),
                model.child_id.in_(descendant_ids),
            )
        )
        statement = self.policy_crud.filters_allowed(
            statement, Action.read, parent_identifier, current_user
        )
        statement = self.policy_crud.filters_allowed(
            statement, Action.read, child_identifier, current_user
        )
        response = await self._session().exec(statement)
        return [self.read_model.model_validate(relation) for relation in response.all()]

    @hierarchy_write
    async def update(
        self,
        current_user: CurrentUserData,
        hierarchy: BaseHierarchyUpdate,
    ) -> BaseHierarchyModelRead:
        """Updates a parent-child relationship."""
        try:
            parent_id, child_id = hierarchy.parent_id, hierarchy.child_id
            session = self._session()
            model = cast(Any, self.model)
            model_alias = cast(Any, aliased(self.model))

            # Check write access to child
            child_subquery = select(model_alias.child_id).join(
                IdentifierTypeLink,
                IdentifierTypeLink.id == model_alias.child_id,
            )
            child_subquery = child_subquery.where(
                and_(
                    model_alias.parent_id == parent_id,
                    model_alias.child_id == child_id,
                )
            )
            child_subquery = self.policy_crud.filters_allowed(
                child_subquery, Action.write, IdentifierTypeLink, current_user
            )

            # Check write access to parent
            parent_subquery = select(model_alias.parent_id).join(
                IdentifierTypeLink,
                IdentifierTypeLink.id == model_alias.parent_id,
            )
            parent_subquery = parent_subquery.where(
                and_(
                    model_alias.parent_id == parent_id,
                    model_alias.child_id == child_id,
                )
            )
            parent_subquery = self.policy_crud.filters_allowed(
                parent_subquery, Action.write, IdentifierTypeLink, current_user
            )

            statement = select(model)
            statement = statement.where(
                and_(
                    model.child_id == child_id,
                    model.parent_id == parent_id,
                    model.child_id.in_(child_subquery),
                    model.parent_id.in_(parent_subquery),
                )
            )
            response = await session.exec(statement)
            relation = response.one_or_none()
            if not relation:
                raise HTTPException(status_code=404, detail="Hierarchy not found.")
            updated = hierarchy.model_dump(
                exclude={"parent_id", "child_id"}, exclude_unset=True
            )
            if "label" in updated:
                await self._check_label(parent_id, child_id, hierarchy.label)
                relation.label = hierarchy.label
            if hierarchy.inherit is not None or "label" in updated:
                if hierarchy.inherit is not None:
                    relation.inherit = hierarchy.inherit
                session.add(relation)
                await finish_write(session)
                await self._log_relationship_changes(
                    current_user, {parent_id, child_id}
                )
                # TBD: consider gathering all the commits in one transaction:
                # if self._owns_session:
                #     await self.session.commit()
                # else:
                #     await self.session.flush()
                await session.refresh(relation)
            relation = self.read_model.model_validate(relation)
            return relation
        except Exception as err:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in updating hierarchy: {err}")
            if isinstance(err, HTTPException) and err.status_code in (409, 422):
                raise
            raise HTTPException(status_code=404, detail="Hierarchy not found.")

    # TBD: potentially make parent_id optional:
    # in case a child gets deleted and all parent-child relations to all parents need to be deleted
    @hierarchy_write
    async def delete(
        self,
        current_user: CurrentUserData,
        parent_id: Optional[UUID] = None,
        child_id: Optional[UUID] = None,
    ) -> int:
        """Deletes a parent-child relationship."""
        if parent_id is None and child_id is None:
            logger.error("Error in deleting hierarchy:")
            raise HTTPException(
                status_code=422,
                detail="At least one of parent_id and child_id are required.",
            )
        try:
            session = self._session()
            model = cast(Any, self.model)
            model_alias = cast(Any, aliased(self.model))
            subquery = select(model_alias.child_id).join(
                IdentifierTypeLink,
                IdentifierTypeLink.id == model_alias.child_id,
            )
            if parent_id and child_id:
                subquery = subquery.where(
                    and_(
                        model_alias.parent_id == parent_id,
                        model_alias.child_id == child_id,
                    )
                )
            elif parent_id:
                subquery = subquery.where(model_alias.parent_id == parent_id)
            elif child_id:
                subquery = subquery.where(model_alias.child_id == child_id)
            subquery = self.policy_crud.filters_allowed(
                subquery, Action.own, IdentifierTypeLink, current_user
            )
            statement = delete(self.model)
            if parent_id and child_id:
                statement = statement.where(
                    and_(
                        model.child_id.in_(subquery),
                        model.parent_id == parent_id,
                    )
                )
            if parent_id:
                statement = statement.where(model.parent_id == parent_id)
            if child_id:
                statement = statement.where(model.child_id == child_id)

            statement = statement.returning(model.parent_id, model.child_id)
            response = await session.exec(statement)
            removed = response.all()
            await self._log_relationship_changes(
                current_user, {identifier for pair in removed for identifier in pair}
            )
            await finish_write(session)

            return len(removed)
            # TBD: consider if 0 rows deleted should raise a 404 or
            # return 0 and let the client decide if that is an error or not.
            # deleted_rows = response.rowcount
            # if deleted_rows == 0:
            #     raise HTTPException(status_code=404, detail="Hierarchy not found.")
            # return deleted_rows

        except Exception as e:
            session = self._session()
            await session.rollback()
            logger.error(f"Error in deleting hierarchy: {e}")
            raise HTTPException(status_code=404, detail="Hierarchy not found.")


class ResourceHierarchyCRUD(
    BaseHierarchyCRUD[
        ResourceHierarchy,
        BaseHierarchyCreate,
        ResourceHierarchyRead,
        ResourceHierarchyUpdate,
    ]
):
    """CRUD for resource hierarchies."""

    def __init__(self, session: Optional[AsyncSession] = None):
        super().__init__(
            ResourceHierarchy, ResourceHierarchy, ResourceHierarchyRead, session=session
        )

    async def create(  # type: ignore[override]
        self,
        current_user: CurrentUserData,
        parent_id: UUID,
        # child_type: ResourceType,
        child_id: UUID,
        inherit: Optional[bool] = False,
        label: Optional[str] = None,
    ) -> ResourceHierarchyRead:
        """Creates a new resource hierarchy."""
        hierarchy = await super().create(
            current_user,
            parent_id,
            child_id,
            inherit,
            label,
        )
        return ResourceHierarchyRead.model_validate(hierarchy)

    @hierarchy_write
    async def reorder_children(  # noqa: C901
        self,
        current_user: CurrentUserData,
        parent_id: UUID,
        child_id: UUID,
        position: str,
        other_child_id: Optional[UUID] = None,
    ) -> None:
        """Reorders the children of a parent resource."""
        types_by_id = await get_types_by_id(self.session, {child_id, parent_id})
        child_type = types_by_id[child_id]
        print("=== ResourceHierarchyCRUD.reorder_children - child_type ===")
        print(child_type)
        print("=== ResourceHierarchyCRUD.reorder_children - ResourceType ===")
        print(ResourceType.list())
        if child_type not in ResourceType.list():
            raise HTTPException(
                status_code=400,
                detail=f"{child_type} does not support reordering.",
            )
        parent_type = types_by_id[parent_id]
        if parent_type not in ResourceType.list():
            raise HTTPException(
                status_code=400,
                detail=f"{parent_type} does not support reordering.",
            )
        try:
            session = self._session()
            model = cast(Any, self.model)
            # Ensure user has connect permissions on parent resource:
            parent_access_request = AccessRequest(
                resource_id=parent_id,
                action=Action.connect,
                current_user=current_user,
            )
            if not await self.policy_crud.allows(parent_access_request):
                raise HTTPException(status_code=403, detail="Forbidden.")

            # Fetch the children of the parent resource
            child_access_request = AccessRequest(
                resource_id=child_id,
                action=Action.write,
                current_user=current_user,
            )
            if not await self.policy_crud.allows(child_access_request):
                raise HTTPException(status_code=403, detail="Forbidden.")

            if other_child_id:
                other_child_access_request = AccessRequest(
                    resource_id=other_child_id,
                    action=Action.write,
                    current_user=current_user,
                )
                if not await self.policy_crud.allows(other_child_access_request):
                    raise HTTPException(status_code=403, detail="Forbidden.")

            # Get all children of the parent resource - no matter the access rights:
            statement = select(self.model)
            statement = statement.where(model.parent_id == parent_id)
            statement = statement.order_by(model.order)
            children_result = await session.exec(statement)
            children = cast(List[ResourceHierarchy], children_result.all())

            # Find the old and new positions of the child
            old_position: Optional[int] = None
            moving_child: Optional[ResourceHierarchy] = None
            new_position: Optional[int] = None
            for child in children:
                if child.child_id == child_id:
                    old_position = child.order
                    moving_child = child
                if other_child_id and child.child_id == other_child_id:
                    if position == "before":
                        new_position = cast(int, child.order) - 1
                    elif position == "after":
                        new_position = cast(int, child.order)
                else:
                    if position == "start":
                        new_position = 0
                    elif position == "end":
                        new_position = len(children)

            old_position = cast(int, old_position)
            new_position = cast(int, new_position)
            moving_child = cast(ResourceHierarchy, moving_child)

            if old_position < new_position:
                moving_child.order = new_position
                for i in range(old_position, new_position):
                    children[i].order = i
            else:
                moving_child.order = new_position + 1
                for i in range(new_position, old_position - 1):
                    children[i].order = cast(int, children[i].order) + 1

            # Update the database
            await finish_write(session)
            await self._log_relationship_changes(
                current_user, {parent_id, *(child.child_id for child in children)}
            )
            # TBD: consider gathering all the commits in one transaction:
            # if self._owns_session:
            #     await self.session.commit()
            # else:
            #     await self.session.flush()

        except Exception as err:
            logger.error(f"Error in reordering children: {err}")
            raise HTTPException(status_code=403, detail="Forbidden.")


class IdentityHierarchyCRUD(
    BaseHierarchyCRUD[
        IdentityHierarchy,
        BaseHierarchyCreate,
        IdentityHierarchyRead,
        IdentityHierarchyUpdate,
    ]
):
    """CRUD for resource hierarchies."""

    def __init__(self, session: Optional[AsyncSession] = None):
        super().__init__(
            IdentityHierarchy, IdentityHierarchy, IdentityHierarchyRead, session=session
        )

    async def read_for_self_sync(
        self,
        current_user: CurrentUserData,
        parent_id: UUID,
        child_id: UUID,
    ) -> List[IdentityHierarchyRead]:
        """Reads the exact Azure-group membership link for token-backed self-sync."""
        if child_id != current_user.user_id:
            return []
        if parent_id not in (current_user.azure_token_groups or []):
            return []

        response = await self._session().exec(
            select(IdentityHierarchy).where(
                IdentityHierarchy.parent_id == parent_id,
                IdentityHierarchy.child_id == child_id,
            )
        )
        return [self.read_model.model_validate(relation) for relation in response.all()]
