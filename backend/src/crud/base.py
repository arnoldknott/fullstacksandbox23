import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from os import makedirs, path, remove, rename
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    List,
    Optional,
    Self,
    Type,
    TypeVar,
    TypedDict,
    cast,
)

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased, class_mapper, selectinload, with_loader_criteria
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import SQLModel, asc, col, delete, desc, select
from sqlmodel.ext.asyncio.session import AsyncSession

from core.cache import encryption
from core.databases import get_async_session
from crud.access import (
    AccessLoggingCRUD,
    AccessPolicyCRUD,
    IdentityHierarchyCRUD,
    ResourceHierarchyCRUD,
)
from crud.transactions import finish_write, hierarchy_write
from models.access import (
    AccessLogCreate,
    AccessPolicyCreate,
    AccessPolicyDelete,
    AccessRequest,
    IdentifierTypeLink,
    IdentityHierarchy,
    ResourceHierarchy,
)
from models.base import (
    BaseExtendedSQLModel,
    BaseReadSQLModel,
    BaseSQLModel,
)

if TYPE_CHECKING:
    pass
from core.types import (
    Action,
    CollectionInclude,
    CollectionSort,
    CurrentUserData,
    IdentityType,
    ResourceType,
    SortDirection,
)

logger = logging.getLogger(__name__)

BaseModelType = TypeVar("BaseModelType", bound=BaseSQLModel)
BaseSchemaTypeCreate = TypeVar("BaseSchemaTypeCreate", bound=SQLModel)
BaseSchemaTypeRead = TypeVar("BaseSchemaTypeRead", bound=SQLModel)
BaseSchemaTypeUpdate = TypeVar("BaseSchemaTypeUpdate", bound=SQLModel)


class SubmittedHierarchy(TypedDict):
    # None marks the end held by the entity being created.
    parent_id: Optional[uuid.UUID]
    child_id: Optional[uuid.UUID]
    inherit: bool
    label: Optional[str]
    order: Optional[int]


@dataclass(frozen=True)
class SubmittedRelations:
    """Access policies and relationships submitted with a new entity."""

    access_policies: list[dict[str, Any]]
    hierarchies: list[SubmittedHierarchy]
    public: bool
    public_action: Optional[Action]


@dataclass(frozen=True)
class EntityCollectionSnapshot:
    items: list[BaseExtendedSQLModel]
    cursor: int


class BaseCRUD(
    Generic[
        BaseModelType,
        BaseSchemaTypeCreate,
        BaseSchemaTypeRead,
        BaseSchemaTypeUpdate,
    ],
):
    """Base class for CRUD operations."""

    def __init__(
        self,
        base_model: Type[BaseModelType],
        directory: Optional[str] = None,
        allow_public_create: Optional[bool] = False,
        session: Optional[AsyncSession] = None,
        extended_model: Optional[Type[SQLModel]] = None,
    ):
        """Provides a database session for CRUD operations.

        The session is typed as non-Optional `AsyncSession` because the contract
        of this class requires usage via `async with crud_instance:` which
        guarantees `__aenter__` populates the session before any method runs.
        When `session=None` is passed in, the attribute is initialised with a
        sentinel cast and replaced inside `__aenter__`.
        """
        # Cast acknowledges the contract: usage outside of `async with` is unsupported.
        self.session: AsyncSession = cast(AsyncSession, session)
        self._owns_session = False if session else True
        self.model = base_model
        self.data_directory = directory
        self.allow_public_create = allow_public_create
        self.extended_model = extended_model or getattr(base_model, "Extended", None)
        self.encrypted_fields = getattr(base_model, "__encrypted_fields__", frozenset())
        if base_model.__name__ in ResourceType.list():
            self.entity_type = ResourceType(self.model.__name__)
            self.type = ResourceType
            self.hierarchy_CRUD = ResourceHierarchyCRUD
            self.hierarchy = ResourceHierarchy
            self.relations = ResourceHierarchy.relations
        elif base_model.__name__ in IdentityType.list():
            self.entity_type = IdentityType(self.model.__name__)
            self.type = IdentityType
            self.hierarchy_CRUD = IdentityHierarchyCRUD
            self.hierarchy = IdentityHierarchy
            self.relations = IdentityHierarchy.relations
        else:
            raise ValueError(
                f"{base_model.__name__} is not a valid ResourceType or IdentityType"
            )

        self.policy_crud = (
            AccessPolicyCRUD(session=self.session) if session else AccessPolicyCRUD()
        )
        self.logging_crud = (
            AccessLoggingCRUD(session=self.session) if session else AccessLoggingCRUD()
        )

    async def __aenter__(self) -> Self:
        """Returns a database session."""
        if not self.session:
            self.session = await get_async_session()
            self.policy_crud = AccessPolicyCRUD(session=self.session)
            self.logging_crud = AccessLoggingCRUD(session=self.session)
            self._owns_session = True
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Closes the database session."""
        if self._owns_session:
            await self.session.close()
            self.session = cast(AsyncSession, None)
            self._owns_session = False

    def bind_session(self, session: AsyncSession) -> None:
        """Use a caller-owned session for this CRUD operation."""
        self.session = session
        self.policy_crud = AccessPolicyCRUD(session=session)
        self.logging_crud = AccessLoggingCRUD(session=session)
        self._owns_session = False

    def _encryption_location(self, object_id: uuid.UUID) -> str:
        """Binds an encrypted field's ciphertext to its table row."""
        return f"{self.model.__tablename__}:{object_id}"

    def _decrypt_in_place(  # noqa: C901
        self, instance, _seen: Optional[dict[int, BaseSQLModel]] = None
    ) -> None:
        """Replace encryption envelopes with plaintext on a row and its loaded children.

        Encrypted children reached through a parent relationship (for example a
        question's answers) never pass through their own CRUD read, so decrypt
        them here. Detaching first ensures a later commit cannot flush plaintext
        back into an encrypted column. `_seen` guards against relationship cycles.
        """
        if instance is None:
            return
        _seen = _seen if _seen is not None else {}
        if id(instance) in _seen:
            return
        _seen[id(instance)] = instance
        for relationship in class_mapper(type(instance)).relationships:
            if relationship.key not in instance.__dict__:
                continue
            related = instance.__dict__.get(relationship.key)
            if related is None:
                continue
            children = related if isinstance(related, (list, tuple, set)) else [related]
            for child in children:
                self._decrypt_in_place(child, _seen)
        encrypted_fields = getattr(type(instance), "__encrypted_fields__", frozenset())
        if not encrypted_fields:
            return
        if sa_inspect(instance).persistent:
            self.session.expunge(instance)
        location = f"{type(instance).__tablename__}:{instance.id}"
        for field in encrypted_fields:
            envelope = getattr(instance, field, None)
            if envelope is not None:
                setattr(
                    instance,
                    field,
                    encryption.decrypt(location, field, envelope),
                )

    # async def _write_policy(
    #     self,
    #     resource_id: uuid.UUID,
    #     action: Action,
    #     current_user: "CurrentUserData",
    # ):
    #     """Creates an access policy entry."""
    #     access_policy = AccessPolicy(
    #         resource_id=resource_id,
    #         action=action,
    #         identity_id=current_user.user_id,
    #     )
    #     # This needs a round-trip to database, as the policy-CRUD takes care of access control
    #     async with self.policy_CRUD as policy_CRUD:
    #         await policy_CRUD.create(access_policy, current_user)

    # move to AccessLoggingCRUD or use/rewrite the on log_access from there?
    # def _add_log_to_session(
    #     self,
    #     object_id: uuid.UUID,
    #     action: Action,
    #     current_user: "CurrentUserData",
    #     status_code: int,
    # ):
    #     """Creates an access log entry."""
    #     access_log = AccessLog(
    #         resource_id=object_id,
    #         action=action,
    #         identity_id=current_user.user_id if current_user else None,
    #         status_code=status_code,
    #     )
    #     self.session.add(access_log)

    # async def _write_log(
    #     self,
    #     object_id: uuid.UUID,
    #     action: Action,
    #     current_user: "CurrentUserData",
    #     status_code: int,
    # ):
    #     """Creates an access log entry."""
    #     self._add_log_to_session(object_id, action, current_user, status_code)
    #     await self.session.commit()

    def _add_identifier_type_link_to_session(
        self,
        object_id: uuid.UUID,
        type: Optional[ResourceType | IdentityType] = None,
    ):
        """Adds resource type link entry to session."""
        type = type or self.entity_type
        identifier_type_link = IdentifierTypeLink(
            id=object_id,
            type=self.entity_type,
        )

        statement = insert(IdentifierTypeLink).values(identifier_type_link.model_dump())
        statement = statement.on_conflict_do_nothing(index_elements=["id"])
        return statement

    async def _write_identifier_type_link(
        self, object_id: uuid.UUID, type: Optional[ResourceType | IdentityType] = None
    ):
        """Creates an resource type link entry."""
        statement = self._add_identifier_type_link_to_session(object_id, type)
        await self.session.exec(statement)
        await finish_write(self.session)

    def _provide_data_directory(
        self,
    ):
        """Checks if a file path exists and if not creates it."""
        try:
            if not path.exists(f"/data/appdata/{self.data_directory}"):
                makedirs(f"/data/appdata/{self.data_directory}")
            return True
        except Exception as e:
            raise Exception(f"Path not found: {e}")

    @staticmethod
    def parent_hierarchies(
        parent_id: Optional[uuid.UUID] = None,
        inherit: Optional[bool] = False,
        label: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Turn the parent of a new entity into its submitted `hierarchies`."""
        if parent_id is None:
            if label is not None:
                raise HTTPException(
                    status_code=422, detail="A relationship label requires a parent."
                )
            if inherit:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot inherit permissions without a parent.",
                )
            return []
        return [
            {
                "parent_id": parent_id,
                "child_id": None,
                "inherit": bool(inherit),
                "label": label,
            }
        ]

    @staticmethod
    def _parse_relations(
        access_policies: Sequence[dict[str, Any]] = (),
        hierarchies: Sequence[dict[str, Any]] = (),
        submitted_id: Optional[str] = None,
        public: Optional[bool] = False,
        public_action: Optional[Action] = None,
    ) -> SubmittedRelations:
        """Validate the access policies and relationships submitted with a new entity.

        In `hierarchies`, the new entity is the end that is `None` or the client's
        `new_*` id in `submitted_id`. Raised before anything gets created.
        """
        public_policies = [
            policy for policy in access_policies if policy.get("public", False)
        ]
        if len(public_policies) + bool(public) > 1:
            raise HTTPException(
                status_code=409, detail="Only one public access policy is allowed."
            )
        if public_policies:
            # Creating the entity writes its public access policy:
            public, public_action = True, public_policies[0].get("action", Action.read)
        if public_action is not None:
            try:
                public_action = Action(public_action)
            except ValueError as error:
                raise HTTPException(
                    status_code=422, detail="Invalid public action."
                ) from error
        new_id = submitted_id if str(submitted_id).startswith("new_") else None
        parsed: list[SubmittedHierarchy] = []
        for hierarchy in hierarchies:
            ends = [hierarchy.get("parent_id"), hierarchy.get("child_id")]
            is_entity = [end is None or (new_id and end == new_id) for end in ends]
            if is_entity.count(True) != 1:
                raise HTTPException(
                    status_code=422,
                    detail="Submitted hierarchies must connect the new entity.",
                )
            try:
                parent_id, child_id = (
                    None if entity else uuid.UUID(str(end))
                    for end, entity in zip(ends, is_entity)
                )
            except ValueError as error:
                raise HTTPException(
                    status_code=422, detail="Invalid hierarchy id."
                ) from error
            if any(
                (link["parent_id"], link["child_id"]) == (parent_id, child_id)
                for link in parsed
            ):
                continue
            parsed.append(
                {
                    "parent_id": parent_id,
                    "child_id": child_id,
                    "inherit": bool(hierarchy.get("inherit", False)),
                    "label": hierarchy.get("label"),
                    "order": hierarchy.get("order"),
                }
            )
        return SubmittedRelations(
            access_policies=[
                policy for policy in access_policies if not policy.get("public", False)
            ],
            hierarchies=parsed,
            public=bool(public),
            public_action=public_action,
        )

    @hierarchy_write
    async def create(  # noqa: C901
        self,
        object: BaseSchemaTypeCreate | dict[str, Any],
        current_user: Optional["CurrentUserData"] = None,
        *,
        public: Optional[bool] = False,
        public_action: Optional[Action] = None,
        access_policies: Sequence[dict[str, Any]] = (),
        hierarchies: Sequence[dict[str, Any]] = (),
        submitted_id: Optional[str] = None,
    ) -> BaseModelType:
        """Creates a new object with its access policies and relationships.

        Everything commits together or not at all:
        - the object, its access log and the owner access policy,
        - the public access policy from `public` or a public entry of `access_policies`,
        - the other `access_policies`; a `resource_id` that is missing or a `new_*` id
          becomes the object's id,
        - the `hierarchies`, where the object is the end that is `None` or equals
          `submitted_id`: links to children in their submitted `order`, then links
          to parents. Each goes through its CRUD with the usual authorization checks.

        Public creation requires:
        - self.allow_public_create = True
        - public = True
        - current_user = None
        """
        logger.info("BaseCRUD.create")

        database_object: Optional[BaseModelType] = None
        try:
            # Early validation
            relations = self._parse_relations(
                access_policies, hierarchies, submitted_id, public, public_action
            )
            parent_ids = [
                link["parent_id"]
                for link in relations.hierarchies
                if link["parent_id"] is not None
            ]

            # Determine if this is a public (unauthenticated) creation
            is_public_creation = (
                self.allow_public_create and relations.public and not current_user
            )

            # Validate that current_user is present when required
            if not is_public_creation and not current_user:
                raise HTTPException(
                    status_code=401,
                    detail="Authentication required.",
                )
            elif not current_user:
                if self.entity_type in (ResourceType.text, ResourceType.number):
                    for parent_id in parent_ids:
                        if not await self.policy_crud.allows(
                            AccessRequest(
                                resource_id=parent_id,
                                action=Action.connect,
                                current_user=None,
                            )
                        ):
                            raise HTTPException(status_code=403, detail="Forbidden.")
                public_user_id = uuid.uuid4()
                await self._write_identifier_type_link(
                    public_user_id, IdentityType.public
                )
                current_user = CurrentUserData(user_id=public_user_id)

            for parent_id in parent_ids:
                parent_access_request = AccessRequest(
                    resource_id=parent_id,
                    action=Action.connect,
                    current_user=current_user,
                )
                if not await self.policy_crud.allows(parent_access_request):
                    logger.error(f"Parent {parent_id} does not allow connect access.")
                    raise HTTPException(status_code=403, detail="Forbidden.")
                # check if requested parent exists:
                query = select(IdentifierTypeLink).where(
                    IdentifierTypeLink.id == parent_id
                )
                parent_response = await self.session.exec(query)
                parent_result = parent_response.one_or_none()
                if parent_result is None:
                    raise HTTPException(
                        status_code=404, detail="Parent resource does not exist."
                    )

            # Create and add database object
            if self.encrypted_fields:
                validation_source = (
                    dict(object) if isinstance(object, dict) else object.model_dump()
                )
                encrypted_plaintext = {
                    field: validation_source[field]
                    for field in self.encrypted_fields
                    if validation_source.get(field) is not None
                }
                for field in self.encrypted_fields:
                    validation_source.pop(field, None)
            else:
                validation_source = object
                encrypted_plaintext = {}
            database_object = self.model.model_validate(validation_source)
            # `id` is populated by `default_factory=uuid.uuid4` on the model field.
            assert database_object.id is not None
            for field, plaintext in encrypted_plaintext.items():
                setattr(
                    database_object,
                    field,
                    encryption.encrypt(
                        self._encryption_location(database_object.id), field, plaintext
                    ),
                )
            await self._write_identifier_type_link(database_object.id)
            self.session.add(database_object)

            # Create access log
            access_log = AccessLogCreate(
                resource_id=database_object.id,
                action=Action.own,
                identity_id=current_user.user_id if current_user else None,
                status_code=201,
            )
            await self.logging_crud.create(access_log)

            # Create owner access policy
            access_policy = AccessPolicyCreate(
                resource_id=database_object.id,
                action=Action.own,
                identity_id=current_user.user_id if current_user else None,
            )

            await self.policy_crud.create(
                access_policy, current_user, allow_override=True
            )

            # Commit the object to the database
            await finish_write(self.session)
            await self.session.refresh(database_object)

            if relations.public:
                public_access_policy = AccessPolicyCreate(
                    resource_id=database_object.id,
                    action=relations.public_action or Action.read,
                    public=True,
                )
                await self.policy_crud.create(
                    public_access_policy,
                    current_user=current_user,
                    allow_override=True,  # Always True - public policies don't need authorization
                )
            await self._create_relations(database_object.id, current_user, relations)

            # Return plaintext to the caller; the envelope stays only in the database.
            self._decrypt_in_place(database_object)
            return database_object

        except Exception as e:
            await self.session.rollback()
            # The rollback discards anything written for the object, including an access
            # log of the failure, so the failure is recorded in the application log only:
            logger.error(
                f"Error in BaseCRUD.create of {self.model.__name__} by user "
                f"{current_user.user_id if current_user else None}: {e}"
            )
            if isinstance(e, HTTPException) and e.status_code in (409, 422):
                raise
            raise HTTPException(
                status_code=403,
                detail=f"{self.model.__name__} - Forbidden.",
            )

    async def _create_relations(
        self,
        entity_id: uuid.UUID,
        current_user: "CurrentUserData",
        relations: SubmittedRelations,
    ) -> None:
        """Write the submitted access policies and relationships of a new entity."""
        for policy in relations.access_policies:
            resource_id = policy.get("resource_id")
            if resource_id is None or str(resource_id).startswith("new_"):
                policy = {**policy, "resource_id": entity_id}
            try:
                access_policy = AccessPolicyCreate(**policy)
            except ValidationError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
            await self.policy_crud.create(access_policy, current_user)
        children = sorted(
            (link for link in relations.hierarchies if link["parent_id"] is None),
            key=lambda link: (link["order"] is None, link["order"] or 0),
        )
        parents = [link for link in relations.hierarchies if link["child_id"] is None]
        hierarchy_crud = self.hierarchy_CRUD(session=self.session)
        for link in [*children, *parents]:
            await hierarchy_crud.create(
                current_user=current_user,
                parent_id=link["parent_id"] or entity_id,
                child_id=link["child_id"] or entity_id,
                inherit=link["inherit"],
                label=link["label"],
            )

    async def create_file(
        self,
        file: UploadFile,
        current_user: "CurrentUserData",
        parent_id: Optional[uuid.UUID] = None,
        inherit: Optional[bool] = False,
    ) -> BaseModelType:
        """Creates new files."""
        file_object = await self.create(
            object={"name": file.filename or "unnamed"},
            current_user=current_user,
            hierarchies=self.parent_hierarchies(parent_id, inherit),
        )
        try:
            self._provide_data_directory()
            disk_file = open(
                f"/data/appdata/{self.data_directory}/{file.filename}", "wb"
            )
            disk_file.write(file.file.read())
            return file_object
        except Exception as e:
            logger.error(f"Error in BaseCRUD.create_file {file.filename}: {e}")
            raise HTTPException(
                status_code=403,
                detail=f"{self.model.__name__} - Forbidden.",
            )

    # TBD: implement a create_if_not_exists method
    # or UPSERT (update or insert)

    # TBD: add "skip_services: Optional[bool] = False"
    # to avoid calling orchestrator from services
    # otherwise it creates a loop!
    # TBD: add skip and limit
    # limit is already implemented, but also limits the children!
    # use with pagination:
    # Model = await model_crud.read(order_by=[Model.name], limit=10)
    # Model = await model_crud.read(order_by=[Model.name], limit=10, offset=10)
    async def read_with_hierarchies(
        self,
        entity: BaseSQLModel | BaseReadSQLModel,
        current_user: Optional["CurrentUserData"] = None,
    ) -> BaseReadSQLModel:
        """Enrich an authorized entity with its immediate outgoing edges."""
        schema: Type[BaseReadSQLModel] | None = getattr(self.model, "Read", None)
        if schema is None:
            raise ValueError(f"{self.model.__name__} has no Read schema")
        if entity.id is None:
            raise ValueError("Hierarchy enrichment requires a persisted entity")
        relationships = await self.hierarchy_CRUD(session=self.session).read(
            current_user, entity.id
        )
        return schema.model_validate(entity, update={"hierarchies": relationships})

    async def read_entity_snapshot(
        self,
        current_user: Optional["CurrentUserData"] = None,
        includes: Optional[set[CollectionInclude]] = None,
        sort: Optional[CollectionSort] = None,
        direction: SortDirection = SortDirection.ascending,
        parent_id: Optional[uuid.UUID] = None,
    ) -> EntityCollectionSnapshot:
        """Reads an optionally enriched entity collection and mutation cursor."""
        requested_includes = includes or set()
        cursor = await self.logging_crud.read_cursor()
        order_by = None
        if sort is not None:
            date_expression = (
                self.logging_crud.last_modified_date_expression(col(self.model.id))
                if sort == CollectionSort.last_modified_date
                else self.logging_crud.creation_date_expression(col(self.model.id))
            )
            date_order = (
                desc(date_expression).nullslast()
                if direction == SortDirection.descending
                else asc(date_expression).nullslast()
            )
            order_by = [date_order, asc(col(self.model.id))]

        filters = None
        descendant_ids: set[uuid.UUID] = set()
        if parent_id is not None:
            hierarchy_crud = self.hierarchy_CRUD(session=self.session)
            descendant_ids = await hierarchy_crud.read_descendant_ids(parent_id)
            filters = [col(self.model.id).in_(descendant_ids)]

        entities = await self.read(
            current_user=current_user, filters=filters, order_by=order_by
        )
        entity_ids = [cast(Any, entity).id for entity in entities]
        include_hierarchies = CollectionInclude.hierarchies in requested_includes
        relationships_by_entity = await self._read_snapshot_relationships(
            current_user=current_user,
            entity_ids=set(entity_ids),
            include_hierarchies=include_hierarchies,
            parent_id=parent_id,
            descendant_ids=descendant_ids,
        )
        date_includes = {
            CollectionInclude.creation_date,
            CollectionInclude.last_modified_date,
        }
        metadata = (
            await self.logging_crud.read_entity_metadata(entity_ids)
            if requested_includes & date_includes
            else {}
        )
        access_rights = (
            await self.policy_crud.read_access_rights(
                entity_ids=entity_ids,
                model=self.model,
                current_user=current_user,
            )
            if CollectionInclude.access_right in requested_includes
            else {}
        )

        if self.extended_model is None:
            raise ValueError(f"{self.model.__name__} has no Extended schema")
        items = []
        for entity in entities:
            item = self.extended_model.model_validate(entity)
            entity_id = cast(Any, entity).id
            entity_metadata = metadata.get(entity_id, {})
            if CollectionInclude.creation_date in requested_includes:
                item.creation_date = entity_metadata.get("creation_date")
            if CollectionInclude.last_modified_date in requested_includes:
                item.last_modified_date = entity_metadata.get("last_modified_date")
            if CollectionInclude.access_right in requested_includes:
                item.access_right = access_rights.get(entity_id)
            if include_hierarchies or parent_id is not None:
                item.hierarchies = relationships_by_entity.get(entity_id, [])
            items.append(item)

        return EntityCollectionSnapshot(items=items, cursor=cursor)

    async def _read_snapshot_relationships(
        self,
        current_user: Optional["CurrentUserData"],
        entity_ids: set[uuid.UUID],
        include_hierarchies: bool,
        parent_id: Optional[uuid.UUID],
        descendant_ids: set[uuid.UUID],
    ) -> dict[uuid.UUID, list]:
        """Edges to parents and children when requested, else the edges inside the scoped tree."""
        hierarchy_crud = self.hierarchy_CRUD(session=self.session)
        if include_hierarchies:
            return await hierarchy_crud.read_adjacent_relationships(
                current_user=current_user, entity_ids=entity_ids
            )
        if parent_id is None:
            return {}
        relationships = await hierarchy_crud.read_tree_relationships(
            current_user=current_user,
            root_id=parent_id,
            descendant_ids=descendant_ids,
        )
        relationships_by_child: dict[uuid.UUID, list] = {}
        for relationship in relationships:
            relationships_by_child.setdefault(relationship.child_id, []).append(
                relationship
            )
        return relationships_by_child

    @staticmethod
    def _read_result(instance: BaseModelType, depth: int = 1) -> BaseModelType:
        """Copy loaded values without revalidation or shared session identity state."""
        relationships = class_mapper(type(instance)).relationships
        relationship_keys = {relationship.key for relationship in relationships}
        values = {
            field: getattr(instance, field)
            for field in type(instance).model_fields
            if field not in relationship_keys
        }
        values.update(
            {
                relationship.key: [] if relationship.uselist else None
                for relationship in relationships
            }
        )
        result = type(instance)(**values)
        if depth == 0:
            return result
        for relationship in relationships:
            if relationship.key not in instance.__dict__:
                continue
            related = instance.__dict__[relationship.key]
            if relationship.uselist:
                value = [
                    BaseCRUD._read_result(child, depth - 1) for child in related or []
                ]
            else:
                value = (
                    BaseCRUD._read_result(related, depth - 1)
                    if related is not None
                    else None
                )
            set_committed_value(result, relationship.key, value)
        return result

    async def read(  # noqa: C901
        self,
        current_user: Optional["CurrentUserData"] = None,
        select_args: Optional[List] = None,
        filters: Optional[List] = None,
        joins: Optional[List] = None,
        order_by: Optional[List] = None,
        group_by: Optional[List] = None,
        having: Optional[List] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> list[BaseSchemaTypeRead]:
        """Generic read method with optional parameters for select_args, filters, joins, order_by, group_by, limit and offset."""
        failed_result: Optional[BaseModelType] = None
        try:
            # TBD: select_args are not compatible with the return type of the method!
            statement = select(*select_args) if select_args else select(self.model)

            statement = self.policy_crud.filters_allowed(
                statement=statement,
                action=Action.read,
                model=self.model,
                current_user=current_user,
            )

            # query relationships:
            # Load each hierarchy child collection in its own access-filtered query so
            # sibling collections add rows instead of multiplying (cartesian) them. The
            # `with_loader_criteria` applies `filters_allowed` to the child entity so
            # reading a parent never grants access to children the user cannot read.
            scoped_relationships = any(
                rel.mapper.class_ is self.model
                for rel in class_mapper(self.model).relationships
            )
            criteria_models = set()
            for relationship in class_mapper(self.model).relationships:
                related_model = self.type.get_model(relationship.mapper.class_.__name__)
                related_attribute = getattr(self.model, relationship.key)
                related_type = self.type(related_model.__name__)

                # Skip relationships that are not part of the configured hierarchy
                # (e.g. direct-FK side tables like User.user_profile / User.user_account);
                # their access is governed by access to the parent model.
                is_hierarchy_relationship = any(
                    (self.entity_type == parent and related_type in children)
                    or (self.entity_type in children and related_type == parent)
                    for parent, children in self.relations.items()
                )
                if not is_hierarchy_relationship:
                    continue

                access_model = (
                    IdentifierTypeLink if scoped_relationships else related_model
                )
                access_ids = self.policy_crud.filters_allowed(
                    select(access_model.id),
                    action=Action.read,
                    model=access_model,
                    current_user=current_user,
                )
                if scoped_relationships:
                    # Keep recursive relationship filters local to each loader, not its subquery.
                    statement = statement.options(
                        selectinload(
                            related_attribute.and_(related_model.id.in_(access_ids))
                        )
                    )
                    continue
                statement = statement.options(selectinload(related_attribute))
                if related_model not in criteria_models:
                    statement = statement.options(
                        with_loader_criteria(
                            related_model,
                            related_model.id.in_(access_ids),
                            include_aliases=True,
                        )
                    )
                    criteria_models.add(related_model)

            if joins:
                for join in joins:
                    statement = statement.join(join)

            if filters:
                for filter in filters:
                    statement = statement.where(filter)

            if order_by:
                for order in order_by:
                    statement = statement.order_by(order)
            elif hasattr(self.model, "id"):
                statement = statement.order_by(asc(col(self.model.id)))

            if group_by:
                statement = statement.group_by(*group_by)

            if having:
                statement = statement.having(*having)

            if limit:
                statement = statement.limit(limit)

            if offset:
                statement = statement.offset(offset)

            response = await self.session.exec(statement)
            results = response.unique().all()

            if not results:
                logger.info(f"No objects found for {self.model.__name__}")
                return []

            failed_result = results[-1]
            # TBD: add logging to accessed children!
            access_logs = [
                AccessLogCreate(
                    resource_id=result.id,  # result might not be available here?
                    action=Action.read,
                    identity_id=current_user.user_id if current_user else None,
                    status_code=200,
                )
                for result in results
            ]
            await self.logging_crud.create_many(access_logs)

            # Replace encryption envelopes with plaintext on the rows and any
            # loaded encrypted children, detaching them so a later commit cannot
            # flush the plaintext back into an encrypted column.
            if not select_args:
                seen: dict[int, BaseSQLModel] = {}
                for result in results:
                    self._decrypt_in_place(result, seen)
                return cast(
                    list[BaseSchemaTypeRead],
                    [self._read_result(result) for result in results],
                )

            return results
        except Exception as err:
            failed_resource_id = failed_result.id if failed_result is not None else None
            if failed_resource_id is not None:
                try:
                    access_log = AccessLogCreate(
                        resource_id=failed_resource_id,
                        action=Action.read,
                        identity_id=current_user.user_id if current_user else None,
                        status_code=404,
                    )
                    await self.logging_crud.create(access_log)
                except Exception as log_error:
                    logger.error(
                        f"Unable to log failed {self.model.__name__} read: {log_error}"
                    )
            logger.error(
                (
                    f"Error in BaseCRUD.read for model {self.model.__name__} with "
                    f"select_args: {select_args},"
                    f"filters: {filters},"
                    f"joins: {joins},"
                    f"order_by: {order_by},"
                    f"group_by: {group_by},"
                    f"having: {having}, "
                    f"limit: {limit},"
                    f"offset: {offset},"
                    f"action: {Action.read},"
                    f"current_user: {current_user},"
                    f"status_code: {404}"
                    f"results in {err}"
                )
            )
            raise HTTPException(
                status_code=404, detail=f"{self.model.__name__} not found."
            ) from err

    async def read_by_id(
        self,
        id: uuid.UUID,
        current_user: Optional["CurrentUserData"] = None,
    ):
        """Reads an object by id."""

        object = await self.read(
            current_user=current_user,
            filters=[col(self.model.id) == id],
        )
        if not object:
            raise HTTPException(
                status_code=404, detail=f"{self.model.__name__} not found."
            )
        return object[0]

    async def read_file_by_id(
        self,
        id: uuid.UUID,
        current_user: Optional["CurrentUserData"] = None,
    ):
        """Reads a file from disk by id."""

        file = await self.read_by_id(id, current_user)
        file_name = getattr(file, "name", None) or "file"
        return FileResponse(
            f"/data/appdata/{self.data_directory}/{file_name}",
            filename=file_name,
        )

    async def update(
        self,
        current_user: Optional["CurrentUserData"],
        object_id: uuid.UUID,
        new: BaseSchemaTypeUpdate | SQLModel,
    ) -> BaseModelType:
        """Updates an object."""
        session = self.session
        try:
            statement = select(self.model).where(col(self.model.id) == object_id)

            statement = self.policy_crud.filters_allowed(
                statement=statement,
                action=Action.write,
                model=self.model,
                current_user=current_user,
            )
            response = await session.exec(statement)
            current = response.unique().one()
            if current is None:
                logger.info(f"Object with id {object_id} not found")
                raise HTTPException(
                    status_code=404, detail=f"{self.model.__name__} not found."
                )
            updated = new.model_dump(exclude_unset=True)
            for key, value in updated.items():
                if key in self.encrypted_fields and value is not None:
                    value = encryption.encrypt(
                        self._encryption_location(object_id), key, value
                    )
                setattr(current, key, value)
            session.add(current)
            assert current.id is not None
            access_log = AccessLogCreate(
                resource_id=current.id,
                action=Action.write,
                identity_id=current_user.user_id if current_user else None,
                status_code=200,
            )
            await self.logging_crud.create(access_log)
            await finish_write(session)
            await session.refresh(current)
            self._decrypt_in_place(current)
            return current
        except Exception as e:
            await session.rollback()
            try:
                current_id = (
                    getattr(current, "id", None) if "current" in locals() else None  # type: ignore[possibly-undefined]
                )
                if current_id:
                    access_log = AccessLogCreate(
                        resource_id=current_id,
                        action=Action.write,
                        identity_id=current_user.user_id if current_user else None,
                        status_code=404,
                    )
                    await self.logging_crud.create(access_log)
            except Exception as log_error:
                logger.error(
                    f"Error in BaseCRUD.update with parameters object_id: {object_id}, action: {Action.write}, current_user: {current_user}, status_code: {404} results in {log_error}"
                )
            logger.error(f"Error in BaseCRUD.update: {e}")
            raise HTTPException(
                status_code=404, detail=f"{self.model.__name__} not updated."
            )

    async def update_file(
        self, file_id: uuid.UUID, current_user: "CurrentUserData", file: UploadFile
    ) -> BaseModelType:
        """Updates a file."""
        try:
            # This does not really change anything in the metadata, but ensures that the access control is applied:
            # TBD: refactor into only checking the access control and not updating the metadata
            old_metadata = await self.read_by_id(file_id, current_user)
            old_metadata_name = getattr(old_metadata, "name", None) or "file"
            # Use the read result directly for update; only access control matters here.
            same_metadata = await self.update(current_user, file_id, old_metadata)
            with open(
                f"/data/appdata/{self.data_directory}/{old_metadata_name}",
                "wb",
            ) as disk_file:
                disk_file.write(file.file.read())
            return same_metadata
        except Exception as e:
            logger.error(f"Error in BaseCRUD.update_file {file_id}: {e}")
            raise HTTPException(
                status_code=403,
                detail=f"{self.model.__name__} - Forbidden.",
            )

    async def update_file_metadata(
        self,
        file_id: uuid.UUID,
        current_user: "CurrentUserData",
        metadata: BaseSchemaTypeUpdate,
    ) -> BaseModelType:
        """Updates a file's metadata and renames the file on disk."""
        try:
            old_metadata = await self.read_by_id(file_id, current_user)
            old_metadata = old_metadata.model_dump()
            new_metadata = await self.update(current_user, file_id, metadata)
            new_metadata_name = getattr(new_metadata, "name", None) or "file"
            rename(
                f"/data/appdata/{self.data_directory}/{old_metadata['name']}",
                f"/data/appdata/{self.data_directory}/{new_metadata_name}",
            )
            return new_metadata
        except Exception as e:
            logger.error(f"Error in BaseCRUD.update_metadata_file {file_id}: {e}")
            raise HTTPException(
                status_code=403,
                detail=f"{self.model.__name__} - Forbidden.",
            )

    @hierarchy_write
    async def delete(  # noqa: C901
        self,
        current_user: "CurrentUserData",
        object_id: uuid.UUID,
    ) -> None:
        """Deletes an object."""
        try:
            model_alias = aliased(self.model)
            subquery = (
                select(col(model_alias.id))
                .distinct()
                .where(col(model_alias.id) == object_id)
            )
            # subquery = self.policy_CRUD.filters_allowed(
            subquery = self.policy_crud.filters_allowed(
                statement=subquery,
                action=Action.own,
                model=model_alias,
                current_user=current_user,
            )
            statement = delete(self.model).where(col(self.model.id).in_(subquery))
            result = await self.session.exec(statement)

            if result.rowcount == 0:
                logger.info(f"Object with id {object_id} not found")
                raise HTTPException(
                    status_code=404, detail=f"{self.model.__name__} not found."
                )
            await finish_write(self.session)

            hierarchy_CRUD = self.hierarchy_CRUD(session=self.session)

            # Delete all hierarchy entries for the object
            # Delete all parent-child relationships, where object_id is parent:
            await hierarchy_CRUD.delete(current_user=current_user, parent_id=object_id)

            # Delete all parent-child relationships, where object_id is child:
            await hierarchy_CRUD.delete(current_user=current_user, child_id=object_id)

            # Delete all access policies, where object_id is resource:
            # The resource_id can be an identity_id!
            # TBD: write a test for deleting a policy, where the resource_id is an identity_id
            await self.policy_crud.delete(
                current_user,
                AccessPolicyDelete(resource_id=object_id),
            )
            if self.type == IdentityType:
                await self.policy_crud.delete(
                    current_user,
                    AccessPolicyDelete(identity_id=object_id),
                )

            # Create the successful access log
            access_log = AccessLogCreate(
                resource_id=object_id,
                action=Action.own,
                identity_id=current_user.user_id,
                status_code=200,
            )
            await self.logging_crud.create(access_log)

            # Leave the identifier type link, as it's referred to the log table, which stays even after deletion
            # Only identifier-type links and logs stay, when a resource is deleted.
            # await self._delete_identifier_type_link(object_id)
            # self.session = self.logging_CRUD.add_log_to_session(
            #     access_log, self.session
            # )
            # self._add_log_to_session(object_id, own, current_user, 200)

            return None

        except Exception as e:
            await self.session.rollback()
            try:
                access_log = AccessLogCreate(
                    resource_id=object_id,
                    action=Action.own,
                    identity_id=current_user.user_id,
                    status_code=404,
                )

                await self.logging_crud.create(access_log)
            except Exception as log_error:
                logger.error(
                    f"Error in BaseCRUD.delete with parameters object_id: {object_id}, action: {Action.own}, current_user: {current_user}, status_code: {404} results in  {log_error}"
                )
            logger.error(f"Error in BaseCRUD.delete: {e}")
            raise HTTPException(
                status_code=404, detail=f"{self.model.__name__} not deleted."
            )

    async def delete_file(
        self,
        file_id: uuid.UUID,
        current_user: "CurrentUserData",
    ) -> None:
        """Deletes a file."""
        try:
            file_metadata = await self.read_by_id(file_id, current_user)
            file_metadata = file_metadata.model_dump()
            await self.delete(current_user, file_id)
            remove(f"/data/appdata/{self.data_directory}/{file_metadata["name"]}")
            return None
        except Exception as e:
            logger.error(f"Error in BaseCRUD.delete_file {file_id}: {e}")
            raise HTTPException(
                status_code=403,
                detail=f"{self.model.__name__} - Forbidden.",
            )
