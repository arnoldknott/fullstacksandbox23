import asyncio
import inspect
import logging
import time
from contextlib import nullcontext
from typing import (
    Any,
    Dict,
    Generic,
    List,
    Literal,
    Optional,
    Type,
    TypedDict,
    TypeVar,
    cast,
    overload,
)
from urllib.parse import parse_qs
from uuid import UUID

import jwt
import socketio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import SQLModel, col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from core.authentication.base import VerifiedIdentity
from core.cache import consume_socketio_admission_ticket, redis_session_client
from core.config import config
from core.databases import get_async_session
from core.security import (
    check_token_against_guards,
    load_session_provider_candidates,
    select_provider_candidate,
)
from core.types import (
    Action,
    CurrentUserData,
    EventGuard,
    GuardTypes,
    IdentityType,
    ResourceType,
)
from crud import register_crud
from crud.access import (
    AccessLoggingCRUD,
    AccessPolicyCRUD,
    BaseHierarchyCRUD,
    ResourceHierarchyCRUD,
    get_types_by_id,
)
from crud.transactions import hierarchy_transaction
from models.access import (
    AccessPolicyCreate,
    AccessPolicyDelete,
    AccessPolicyUpdate,
    AccessRequest,
    BaseHierarchyCreate,
    BaseHierarchyUpdate,
    ResourceHierarchyMove,
)
from models.base import BaseExtendedSQLModel, BaseReadSQLModel
from routers.socketio.v1 import register_namespace, registry_namespaces

logger = logging.getLogger(__name__)

# Connections without `parent-id` cover the whole namespace; parent-scoped
# connections stay out of this room and learn about their tree through `linked`.
UNSCOPED_ROOM = "unscoped"


class SocketAuthenticationExpiredError(Exception):
    pass


class SocketAuthorizationFailedError(Exception):
    pass


BaseSchemaTypeCreate = TypeVar("BaseSchemaTypeCreate", bound=SQLModel)
BaseSchemaTypeRead = TypeVar("BaseSchemaTypeRead", bound=BaseReadSQLModel)
BaseSchemaTypeUpdate = TypeVar("BaseSchemaTypeUpdate", bound=SQLModel)
BaseSchemaTypeExtended = TypeVar("BaseSchemaTypeExtended", bound=BaseExtendedSQLModel)


class QueryStrings(TypedDict, total=False):
    request_access_data: bool
    data_on_connect: bool
    identity_ids: Optional[List[str]]
    resource_ids: Optional[List[str]]
    parent_id: Optional[str]
    join_admin_room: bool


class SocketIoSessionData(TypedDict, total=False):
    """Data stored in the socket.io session."""

    user_name: str
    # current_user: CurrentUserData
    # session_id below is the Redis session-id, not the socket.io session-id (sid)
    session_id: Optional[str]
    query_strings: Optional[QueryStrings]
    snapshot_entity_ids: List[str]


class SubscriptionResult(TypedDict, total=False):
    subscribed: List[str]
    rejected: List[str]
    error: str


class _SubmittedHierarchy(TypedDict):
    # None marks the end held by the entity being created.
    parent_id: Optional[UUID]
    child_id: Optional[UUID]
    inherit: bool
    label: Optional[str]
    order: Optional[int]


class _CreatedLink(TypedDict):
    status: dict
    parent_type: Optional[str]
    child_type: Optional[str]
    ancestor_ids: set[UUID]
    subtree_links: list[tuple[Optional[str], dict]]


class BaseNamespace(
    socketio.AsyncNamespace,
    Generic[
        BaseSchemaTypeCreate,
        BaseSchemaTypeRead,
        BaseSchemaTypeUpdate,
        BaseSchemaTypeExtended,
    ],
):
    """Base class for socket.io namespaces."""

    subscription_batch_limit = 500

    def __init__(
        self,
        server: socketio.AsyncServer,
        namespace: Optional[str] = None,
        room: Optional[str] = None,
        event_guards: List[EventGuard] = [],
        crud=None,
        create_model: Optional[Type[BaseSchemaTypeCreate]] = None,
        read_model: Optional[Type[BaseSchemaTypeRead]] = None,
        read_extended_model: Optional[Type[BaseSchemaTypeExtended]] = None,
        update_model: Optional[Type[BaseSchemaTypeUpdate]] = None,
        callback_on_connect=None,
        callback_on_disconnect=None,
    ):
        super().__init__(namespace=namespace)
        self.event_guards = event_guards
        self.crud = crud
        if crud is not None:
            register_crud(crud)
            register_namespace(crud, namespace)
        self.create_model = create_model
        self.read_model = read_model
        self.read_extended_model = read_extended_model
        self.update_model = update_model
        self.server = server
        self.namespace = namespace
        self.room = room  # use in hierarchical resource system for parent resource id and/or identity (group) id? Can be assigned after authentication by using enter_room()
        self.callback_on_connect = callback_on_connect
        self.callback_on_disconnect = callback_on_disconnect
        self._expiry_tasks: dict[str, asyncio.Task] = {}

    @staticmethod
    def _expiry_delay(session_id: str, token_payload: VerifiedIdentity | dict) -> float:
        ttl = redis_session_client.ttl(f"session:{session_id}")
        if not isinstance(ttl, int) or ttl < 0:
            return 0
        claims = (
            token_payload.claims
            if isinstance(token_payload, VerifiedIdentity)
            else token_payload
        )
        expiration = claims.get("exp")
        token_ttl = (
            max(0, float(expiration) - time.time())
            if isinstance(expiration, (int, float))
            else float(ttl)
        )
        return min(float(ttl), token_ttl)

    async def _end_expired_socket(self, sid: str) -> None:
        await self._emit_status(
            sid, {"error": "access", "code": "authentication-expired"}
        )
        await self.server.disconnect(sid, namespace=self.namespace)

    async def _watch_authentication_expiry(
        self, sid: str, session_id: str, token_payload: VerifiedIdentity | dict
    ) -> None:
        current_payload = token_payload
        try:
            while True:
                delay = self._expiry_delay(session_id, current_payload)
                await asyncio.sleep(max(delay, 0.25))
                try:
                    current_payload = await self._get_token_payload_if_authenticated(
                        session_id
                    )
                except Exception:
                    await self._end_expired_socket(sid)
                    return
        except asyncio.CancelledError:
            return

    def _schedule_authentication_expiry(
        self, sid: str, session_id: str, token_payload: VerifiedIdentity | dict
    ) -> None:
        previous = self._expiry_tasks.pop(sid, None)
        if previous is not None:
            previous.cancel()
        self._expiry_tasks[sid] = asyncio.create_task(
            self._watch_authentication_expiry(sid, session_id, token_payload)
        )

    async def _get_token_payload_if_authenticated(
        self, session_id: str, guards: GuardTypes | None = None
    ) -> VerifiedIdentity | dict:
        """Get the guard-selected token payload from all valid session providers."""
        logger.info("🧦 Getting token payload from cache")
        guards = guards or getattr(self, "_connection_guards", None)
        candidates = await load_session_provider_candidates(
            session_id, [f"api://{config.API_SCOPE}/socketio"]
        )
        if not candidates:
            raise ConnectionRefusedError("Authorization failed.")
        if guards is not None:
            try:
                selected = select_provider_candidate(candidates, guards)
            except HTTPException as error:
                raise SocketAuthorizationFailedError("Authorization failed.") from error
            if selected is None:
                return {}
            return selected
        return candidates[0]

    async def _leave_protected_rooms(self, sid: str) -> None:
        """Remove rooms whose authorization may have changed."""
        protected_prefixes = ("resource:", "identity:", "parent:", "role:")
        rooms = self.server.rooms(sid, self.namespace or "/")
        if inspect.isawaitable(rooms):
            rooms = await rooms
        rooms = list(rooms)
        for room in rooms:
            if room.startswith(protected_prefixes):
                await self.server.leave_room(sid, room, namespace=self.namespace)

    async def _leave_resource_rooms(self, sid: str, resource_id: UUID | str) -> None:
        for prefix in ("resource:", "parent:"):
            await self.server.leave_room(
                sid, f"{prefix}{resource_id}", namespace=self.namespace
            )

    def _get_event_guards(self, event: str) -> GuardTypes:
        """Every admitted event must have a declared policy."""
        for declaration in self.event_guards:
            if declaration.event == event:
                return declaration.guards
        raise ConnectionRefusedError("Event has no admission policy.")

    async def _get_session_data(self, sid: str) -> SocketIoSessionData:
        """Get socketio session data from the socketio server."""
        logger.info(f"🧦 Get session data for client with session id {sid}.")
        try:
            session_data = await self.server.get_session(sid, namespace=self.namespace)
            return cast(SocketIoSessionData, session_data or {})
        except Exception as err:
            logger.error(
                f"Failed to get session data for client with session id {sid}."
            )
            logger.error(err)
            return {}

    async def _get_session_query_strings(self, sid: str) -> QueryStrings:
        """Get query strings from the socketio session."""
        session_data = await self._get_session_data(sid)
        return cast(QueryStrings, session_data.get("query_strings") or {})

    @overload
    async def _get_session_query_string(
        self, sid: str, key: Literal["request_access_data"]
    ) -> bool: ...

    @overload
    async def _get_session_query_string(
        self, sid: str, key: Literal["join_admin_room"]
    ) -> bool: ...

    @overload
    async def _get_session_query_string(
        self, sid: str, key: Literal["identity_ids"]
    ) -> Optional[List[str]]: ...

    @overload
    async def _get_session_query_string(
        self, sid: str, key: Literal["resource_ids"]
    ) -> Optional[List[str]]: ...

    @overload
    async def _get_session_query_string(
        self, sid: str, key: Literal["parent_id"]
    ) -> Optional[str]: ...

    async def _get_session_query_string(
        self, sid: str, key: str
    ) -> Optional[bool | List[str] | str]:
        """Get one typed query-string value from the socketio session."""
        session_query_strings = await self._get_session_query_strings(sid)
        return session_query_strings.get(key)

    async def _get_session_id(self, sid: str) -> Optional[str]:
        """Get the Redis session id from socketio session data."""
        session_data = await self._get_session_data(sid)
        return session_data.get("session_id")

    async def _get_current_user_and_check_guard(
        self, sid: str, guard_name: str
    ) -> Optional[CurrentUserData]:
        """Check the auth token against the event guards."""

        guards = self._get_event_guards(guard_name)
        session_id = await self._get_session_id(sid)
        if session_id is None:
            if guards.allows_anonymous:
                return await check_token_against_guards(None, guards)
            raise SocketAuthenticationExpiredError("No session id.")
        try:
            token_payload = await self._get_token_payload_if_authenticated(
                session_id, guards
            )
        except SocketAuthorizationFailedError:
            await self._leave_protected_rooms(sid)
            raise
        except Exception as error:
            await self._leave_protected_rooms(sid)
            raise SocketAuthenticationExpiredError("Authentication expired.") from error
        try:
            return await check_token_against_guards(token_payload, guards)
        except HTTPException as error:
            await self._leave_protected_rooms(sid)
            raise SocketAuthorizationFailedError("Authorization failed.") from error

    async def _get_all(  # noqa: C901
        self,
        sid: str,
        current_user: Optional[CurrentUserData] = None,
        request_access_data: bool = False,
        parent_id: Optional[UUID] = None,
    ):
        """Get all event for socket.io namespaces."""
        logger.info(f"🧦 Get all data request from client {sid}.")
        if self.crud is None:
            return
        try:
            # Do all database work first and serialize while the session is alive,
            # then release the connection before emitting over the network.
            payloads_to_transfer = []
            async with self.crud() as crud:
                scope_descendant_ids = None
                filters = None
                if parent_id is not None:
                    hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
                    scope_descendant_ids = await hierarchy_crud.read_descendant_ids(
                        parent_id
                    )
                    filters = [col(crud.model.id).in_(scope_descendant_ids)]
                data = await crud.read(current_user, filters=filters)

                if self.read_model is not None:
                    for idx, item in enumerate(data):
                        data[idx] = self.read_model.model_validate(item)

                for item in data:
                    if request_access_data:
                        item = await self._attach_access_data(
                            sid,
                            item,
                            current_user,
                            crud.session,
                            scope_descendant_ids=scope_descendant_ids,
                        )
                    payloads_to_transfer.append((item.id, item.model_dump(mode="json")))

            # Connection is back in the pool; emit without holding it.
            for item_id, payload in payloads_to_transfer:
                if item_id not in self.server.rooms(sid, self.namespace or "/"):
                    await self.server.enter_room(
                        sid, f"resource:{str(item_id)}", namespace=self.namespace
                    )
                await self.server.emit(
                    "transferred",
                    payload,
                    namespace=self.namespace,
                    to=sid,
                )
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to get all data")

    async def _attach_access_data(
        self,
        sid: str,
        resource: BaseSchemaTypeExtended,
        current_user: Optional[CurrentUserData],
        session: AsyncSession,
        scope_descendant_ids: Optional[set[UUID]] = None,
    ) -> BaseSchemaTypeExtended:
        """Get access data from the socketio session."""
        logger.info(f"🧦 Get access data for resource {resource.id} for client {sid}.")
        # Consider splitting the accesss policy and access log CRUDs into separate methods
        try:
            assert self.read_extended_model is not None
            resource = self.read_extended_model.model_validate(resource)
            async with AccessPolicyCRUD(session=session) as policy_crud:
                access_right = await policy_crud.check_access(
                    resource_id=resource.id, current_user=current_user
                )
                resource.access_right = access_right
                try:
                    access_policies = (
                        await policy_crud.read_access_policies_by_resource_id(
                            current_user=current_user, resource_id=resource.id
                        )
                    )
                    if current_user is not None:
                        resource.access_policies = (
                            access_policies if access_policies else None
                        )
                except Exception:
                    access_policies = []
            async with AccessLoggingCRUD(session=session) as logging_crud:
                creation_date = await logging_crud.read_resource_created_at(
                    resource_id=resource.id, current_user=current_user
                )
                resource.creation_date = creation_date if creation_date else None
                last_modified_date = await logging_crud.read_resource_last_modified_at(
                    resource_id=resource.id, current_user=current_user
                )
                resource.last_modified_date = (
                    last_modified_date if last_modified_date else None
                )
            if self.crud is not None:
                hierarchy_crud = self.crud().hierarchy_CRUD(session=session)
                parent_id = await self._get_session_query_string(sid, "parent_id")
                if parent_id is None:
                    adjacent = await hierarchy_crud.read_adjacent_relationships(
                        current_user=current_user, entity_ids={resource.id}
                    )
                    resource.hierarchies = adjacent[resource.id]
                else:
                    resource.hierarchies = await hierarchy_crud.read(
                        current_user=current_user, parent_id=resource.id
                    )
                    descendant_ids = (
                        scope_descendant_ids
                        if scope_descendant_ids is not None
                        else await hierarchy_crud.read_descendant_ids(UUID(parent_id))
                    )
                    allowed_parent_ids = descendant_ids | {UUID(parent_id)}
                    resource_as_child = [
                        relation
                        for relation in await hierarchy_crud.read(
                            current_user=current_user, child_id=resource.id
                        )
                        if relation.parent_id in allowed_parent_ids
                    ]
                    resource.hierarchies = (
                        [*resource.hierarchies, *resource_as_child]
                        if resource.hierarchies
                        else resource_as_child
                    )
        except Exception:
            logger.info(f"🧦 No access data found for {resource.id}.")
        return resource

    async def _emit_status(
        self,
        sid,
        data: object,
        rooms: Optional[List[str]] = None,
        namespace: Optional[str] = None,
    ):
        """Emit a status event to the client."""
        receivers = [sid, "role:Admin"]
        if rooms is not None:
            receivers += rooms
        if namespace is None:
            namespace = self.namespace
        await self.server.emit(
            "status",
            data,
            namespace=namespace,
            to=receivers,
        )

    async def _handle_event_error(
        self,
        sid: str,
        error: Exception,
        *,
        context: str,
        generic_detail: Optional[str] = None,
    ) -> None:
        """Log and emit an event error exactly once where it is finally handled."""
        logger.exception("🧦 %s for client %s.", context, sid)
        if isinstance(error, SocketAuthenticationExpiredError):
            await self._end_expired_socket(sid)
            return
        if isinstance(error, SocketAuthorizationFailedError):
            await self._emit_status(
                sid, {"error": "access", "code": "authorization-failed"}
            )
            return
        await self._emit_status(
            sid,
            {
                "error": "other",
                "detail": generic_detail if generic_detail is not None else str(error),
            },
        )

    async def _get_relationship_types(
        self, session: AsyncSession, parent_id: UUID, child_id: UUID
    ) -> tuple[Optional[str], Optional[str]]:
        """Return parent and child types keyed by their identifiers."""
        types_by_id = await get_types_by_id(session, {parent_id, child_id})
        return (
            types_by_id.get(parent_id),
            types_by_id.get(child_id),
        )

    async def _emit_ancestor_status(
        self,
        status: dict,
        ancestor_ids: set[UUID],
        namespaces: set[Optional[str]],
    ) -> None:
        """Emit copies only to ancestor rooms; sender and admins got the status already."""
        for ancestor_id in ancestor_ids:
            for namespace in namespaces:
                await self.server.emit(
                    "status",
                    {**status, "ancestor_id": str(ancestor_id)},
                    namespace=namespace or self.namespace,
                    to=[f"parent:{ancestor_id}"],
                )

    async def _emit_access_change_to_ancestors(
        self,
        status: dict,
        resource_id: UUID,
        session: AsyncSession,
    ) -> None:
        if self.crud is None:
            return
        hierarchy_crud = self.crud().hierarchy_CRUD(session=session)
        descendant_ids = await hierarchy_crud.read_descendant_ids(resource_id)
        affected_ids = descendant_ids | {resource_id}
        resource_types = await get_types_by_id(session, affected_ids)
        namespaces = {
            registry_namespaces.get(resource_type) or self.namespace
            for resource_type in resource_types.values()
        }
        ancestor_ids = await hierarchy_crud.read_ancestor_ids(resource_id)
        await self._emit_ancestor_status(
            status,
            ancestor_ids | {resource_id},
            namespaces,
        )

    async def _emit_relationship_status(
        self,
        sid: str,
        status: dict,
        parent_type,
        child_rooms: list[str],
        child_type=None,
        ancestor_ids: Optional[set[UUID]] = None,
    ) -> None:
        """Emit child rooms in the child's namespace, parent room in the parent's."""
        parent_namespace = registry_namespaces.get(parent_type) or self.namespace
        child_namespace = registry_namespaces.get(child_type) or self.namespace
        parent_rooms = [f"resource:{status['parent_id']}"]
        await self._emit_status(sid, status, child_rooms, namespace=child_namespace)
        await self._emit_status(sid, status, parent_rooms, namespace=parent_namespace)
        if ancestor_ids:
            await self._emit_ancestor_status(status, ancestor_ids, {child_namespace})
        if self.namespace not in (child_namespace, parent_namespace):
            await self._emit_status(sid, status)

    async def _read_namespaces(
        self, session: AsyncSession, entity_ids: set[UUID]
    ) -> dict[UUID, Optional[str]]:
        types_by_id = await get_types_by_id(session, entity_ids)
        return {
            entity_id: registry_namespaces.get(entity_type) or self.namespace
            for entity_id, entity_type in types_by_id.items()
        }

    async def _read_subtree_links(
        self,
        session: AsyncSession,
        hierarchy_crud: BaseHierarchyCRUD,
        root_id: UUID,
    ) -> list[tuple[Optional[str], dict]]:
        """Relationship statuses for every edge below a newly linked resource."""
        descendant_ids = await hierarchy_crud.read_descendant_ids(root_id)
        edges = await hierarchy_crud.read_subtree_relationships(root_id, descendant_ids)
        namespaces = await self._read_namespaces(session, descendant_ids)
        links = []
        for edge in edges:
            links.append((namespaces.get(edge.child_id), self._linked_status(edge)))
        return links

    @staticmethod
    def _linked_status(edge) -> dict:
        status = {
            "success": "linked",
            "id": str(edge.child_id),
            "parent_id": str(edge.parent_id),
            "inherit": edge.inherit,
            "label": edge.label,
        }
        # Only resource hierarchies order their children:
        order = getattr(edge, "order", None)
        if order is not None:
            status["order"] = order
        return status

    async def _describe_link(
        self, crud, hierarchy_crud: BaseHierarchyCRUD, status: dict
    ) -> _CreatedLink:
        """Gather what announcing an existing relationship needs."""
        parent_id, child_id = UUID(status["parent_id"]), UUID(status["id"])
        parent_type, child_type = await self._get_relationship_types(
            crud.session, parent_id, child_id
        )
        return {
            "status": status,
            "parent_type": parent_type,
            "child_type": child_type,
            "ancestor_ids": await hierarchy_crud.read_ancestor_ids(parent_id),
            "subtree_links": await self._read_subtree_links(
                crud.session, hierarchy_crud, child_id
            ),
        }

    async def _describe_created_parent_link(
        self,
        crud,
        current_user: Optional[CurrentUserData],
        parent_id: UUID,
        child_id: UUID,
        inherit: Optional[bool],
        label: Optional[str],
    ) -> _CreatedLink:
        """Describe the relationship that creating an entity under a parent made."""
        hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
        status = {
            "success": "linked",
            "id": str(child_id),
            "parent_id": str(parent_id),
            "inherit": inherit,
            "label": label,
        }
        if crud.model.__name__ in ResourceType.list():
            hierarchy = await hierarchy_crud.read(
                current_user=current_user, parent_id=parent_id, child_id=child_id
            )
            status["order"] = hierarchy[0].order
        return await self._describe_link(crud, hierarchy_crud, status)

    async def _create_link(
        self,
        crud,
        current_user: CurrentUserData,
        parent_id: UUID,
        child_id: UUID,
        inherit: Optional[bool],
        label: Optional[str],
    ) -> _CreatedLink:
        """Create an authorized relationship and gather what announcing it needs."""
        hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
        edge = await hierarchy_crud.create(
            current_user=current_user,
            parent_id=parent_id,
            child_id=child_id,
            inherit=inherit,
            label=label,
        )
        return await self._describe_link(
            crud, hierarchy_crud, self._linked_status(edge)
        )

    async def _announce_link(self, sid: str, link: _CreatedLink) -> None:
        status = link["status"]
        child_rooms = [f"resource:{status['id']}", f"parent:{status['parent_id']}"]
        await self._emit_relationship_status(
            sid,
            status,
            link["parent_type"],
            child_rooms,
            link["child_type"],
            link["ancestor_ids"],
        )
        # Descendants of the linked resource enter every ancestor scope as well.
        for namespace, link_status in link["subtree_links"]:
            await self._emit_ancestor_status(
                link_status,
                link["ancestor_ids"] | {UUID(status["parent_id"])},
                {namespace},
            )

    @staticmethod
    def _parse_submitted_hierarchies(
        hierarchies: list[dict], submitted_id: Optional[str]
    ) -> list[_SubmittedHierarchy]:
        """Validate relationships submitted with a new entity before creating it.

        Each relationship connects the pending entity, identified by its `new_*` id, to an
        existing entity; `None` marks the pending end.
        """
        parsed: list[_SubmittedHierarchy] = []
        for hierarchy in hierarchies:
            ends = [hierarchy.get("parent_id"), hierarchy.get("child_id")]
            if (
                not submitted_id
                or not str(submitted_id).startswith("new_")
                or ends.count(submitted_id) != 1
            ):
                raise ValueError(
                    "422: Submitted hierarchies must connect the new entity."
                )
            parent_id, child_id = (
                None if end == submitted_id else UUID(str(end)) for end in ends
            )
            parsed.append(
                {
                    "parent_id": parent_id,
                    "child_id": child_id,
                    "inherit": bool(hierarchy.get("inherit", False)),
                    "label": hierarchy.get("label"),
                    "order": hierarchy.get("order"),
                }
            )
        return parsed

    async def _create_submitted_links(
        self,
        crud,
        current_user: CurrentUserData,
        entity_id: UUID,
        hierarchies: list[_SubmittedHierarchy],
        parent_id: Optional[UUID],
    ) -> list[_CreatedLink]:
        """Create the relationships submitted with a new entity.

        Links to children come first in their submitted order, so the links to parents
        announce the complete subtree to the ancestor scopes.
        """
        children = sorted(
            (hierarchy for hierarchy in hierarchies if hierarchy["parent_id"] is None),
            key=lambda hierarchy: (
                hierarchy["order"] is None,
                hierarchy["order"] or 0,
            ),
        )
        parents = [
            hierarchy
            for hierarchy in hierarchies
            if hierarchy["child_id"] is None and hierarchy["parent_id"] != parent_id
        ]
        return [
            await self._create_link(
                crud,
                current_user,
                hierarchy["parent_id"] or entity_id,
                hierarchy["child_id"] or entity_id,
                hierarchy["inherit"],
                hierarchy["label"],
            )
            for hierarchy in [*children, *parents]
        ]

    async def _read_departures(
        self,
        session: AsyncSession,
        hierarchy_crud: BaseHierarchyCRUD,
        scope_ids: set[UUID],
        moved_ids: set[UUID],
    ) -> list[tuple[Optional[str], str, list[str]]]:
        """Moved resources that no longer descend from an ancestor scope."""
        rooms_by_id: dict[UUID, list[str]] = {}
        for scope_id in scope_ids if moved_ids else set():
            remaining_ids = await hierarchy_crud.read_descendant_ids(scope_id)
            for departed_id in moved_ids - remaining_ids:
                rooms_by_id.setdefault(departed_id, []).append(f"parent:{scope_id}")
        namespaces = await self._read_namespaces(session, set(rooms_by_id))
        return [
            (namespaces.get(departed_id), str(departed_id), rooms)
            for departed_id, rooms in rooms_by_id.items()
        ]

    async def _emit_departures(
        self, departures: list[tuple[Optional[str], str, list[str]]]
    ) -> None:
        """Remove resources from the ancestor-scoped views they left."""
        for namespace, entity_id, rooms in departures:
            await self.server.emit(
                "deleted",
                entity_id,
                namespace=namespace or self.namespace,
                to=rooms,
            )

    async def _handle_read_error(
        self, sid: str, resource_id: Optional[UUID], error: Exception
    ) -> None:
        """Handle read-specific recovery before delegating status ownership."""
        if isinstance(
            error,
            (SocketAuthenticationExpiredError, SocketAuthorizationFailedError),
        ):
            if (
                isinstance(error, SocketAuthorizationFailedError)
                and resource_id is not None
            ):
                await self._leave_resource_rooms(sid, resource_id)
            await self._handle_event_error(sid, error, context="Failed to read data")
            return
        if resource_id is not None:
            await self._leave_resource_rooms(sid, resource_id)
        await self.server.emit(
            "deleted",
            resource_id,
            namespace=self.namespace,
            to=sid,
        )
        await self._emit_status(sid, {"success": "deleted", "id": str(resource_id)})
        await self._handle_event_error(
            sid,
            error,
            context="Failed to read data",
            generic_detail=f"Resource {str(resource_id)} not found.",
        )

    async def on_connect(  # noqa: C901
        self,
        sid: str,
        environ,
        auth=None,
    ):
        """Connect event for socket.io namespaces."""
        logger.info(f"🧦 Client connected with session id: {sid}.")
        # Parse 'request-access-data' from query string using urllib.parse.parse_qs
        query_strings = environ.get("QUERY_STRING", "")
        request_access_data = (
            parse_qs(query_strings).get("request-access-data", [""])[0]
            if "request-access-data" in query_strings
            else None
        )
        request_access_data = (
            True
            if request_access_data == "true"
            or request_access_data == "True"
            or request_access_data
            else False
        )
        data_on_connect = (
            parse_qs(query_strings).get("data-on-connect", ["true"])[0].lower()
            != "false"
        )
        identity_ids = (
            parse_qs(query_strings).get("identity-ids", [""])[0].split(",")
            if "identity-ids" in query_strings
            else []
        )
        resource_ids = (
            parse_qs(query_strings).get("resource-ids", [""])[0].split(",")
            if "resource-ids" in query_strings
            else []
        )
        parent_id = (
            parse_qs(query_strings).get("parent-id", [""])[0]
            if "parent-id" in query_strings
            else None
        )
        UUID(parent_id) if parent_id else None
        join_admin_room = (
            parse_qs(query_strings).get("join-admin-room", [""])[0]
            if "join-admin-room" in query_strings
            else ""
        )
        join_admin_room = (
            True
            if join_admin_room == "true" or join_admin_room == "True" or join_admin_room
            else False
        )
        session_query_strings: QueryStrings = {
            "request_access_data": request_access_data,
            "data_on_connect": data_on_connect,
            "identity_ids": identity_ids,
            "resource_ids": resource_ids,
            "join_admin_room": join_admin_room,
        }
        # TBD: consider switching the if and for
        for identity_id in identity_ids:
            if identity_id:
                UUID(identity_id)  # type checking for valid UUID, will raise if invalid
                # Assign the identity id to the room for hierarchical resource system
                # TBD: Is access control necessary here?
                # AccessCRUD.allows(
                #   resource_id=identity_id,
                #   Action=Action.read
                #   identity_id=current_user.identity_id
                # )
                # Nothing is emitted here - the checks are done at reading, before transferring data!
                # If access is added here, move down to after authentication!
                # In cas it's added here, then also add the th try .. except as in submit,
                # that allows public access if no guards are set!
                await self.server.enter_room(
                    sid, f"identity:{identity_id}", namespace=self.namespace
                )
                logger.info(
                    f"🧦 Client with session id {sid} entered room {identity_id}."
                )
        for resource_id in resource_ids:
            UUID(resource_id)  # type checking for valid UUID, will raise if invalid
        # TBD: consider only relying on information from the backend
        # instead of retrieving identities from client side!
        # But allow the frontend client to request identity spaces!
        # print("=== routers - socketio - v1 - on_connect - identity_ids ===")
        # print(identity_ids, flush=True)
        guards = self._get_event_guards("connect")
        ### THis solution works for none-protected events, but a user is logged in anyways:
        current_user = None
        self._connection_guards = guards
        session_data: SocketIoSessionData = {
            "user_name": "Anonymous",
            "query_strings": session_query_strings,
        }
        auth_rejected = False
        token_payload: VerifiedIdentity | dict | None = None
        admission_ticket = auth.get("admission-ticket") if auth else None
        auth_session_id = environ.get("application-session-id")
        if auth_session_id is None and isinstance(admission_ticket, str):
            auth_session_id = consume_socketio_admission_ticket(admission_ticket)
            if auth_session_id is not None:
                environ["application-session-id"] = auth_session_id
        try:
            if auth_session_id is not None:
                authentication_error: Exception | None = None
                try:
                    token_payload = await self._get_token_payload_if_authenticated(
                        auth_session_id
                    )
                except HTTPException as err:
                    if err.status_code == 401:
                        authentication_error = err
                    else:
                        auth_rejected = True
                        logger.exception(
                            "🧦 Authentication service failed while connecting client %s.",
                            sid,
                        )
                        raise ConnectionRefusedError(
                            {
                                "error": "connection",
                                "code": "connection-failed",
                            }
                        ) from err
                except (jwt.PyJWTError, ConnectionRefusedError) as err:
                    authentication_error = err
                except SocketAuthorizationFailedError as err:
                    auth_rejected = True
                    logger.info(
                        "🧦 Client %s is not authorized for namespace %s.",
                        sid,
                        self.namespace,
                    )
                    raise ConnectionRefusedError(
                        {
                            "error": "access",
                            "code": "authorization-failed",
                        }
                    ) from err
                except Exception as err:
                    auth_rejected = True
                    logger.exception(
                        "🧦 Unexpected authentication failure while connecting client %s.",
                        sid,
                    )
                    raise ConnectionRefusedError(
                        {
                            "error": "connection",
                            "code": "connection-failed",
                        }
                    ) from err

                if authentication_error is not None:
                    if not guards.allows_anonymous:
                        auth_rejected = True
                        logger.info(
                            "🧦 Client %s must renew authentication.",
                            sid,
                        )
                        raise ConnectionRefusedError(
                            {
                                "error": "access",
                                "code": "authentication-expired",
                            }
                        ) from authentication_error
                    logger.info(
                        "🧦 Client %s is using anonymous access after authentication failed.",
                        sid,
                    )

            if token_payload is None:
                if not guards.allows_anonymous:
                    auth_rejected = True
                    logger.info("🧦 Client %s did not provide authentication.", sid)
                    raise ConnectionRefusedError(
                        {
                            "error": "access",
                            "code": "authentication-expired",
                        }
                    )
                logger.info(
                    "🧦 Client %s accessing namespace %s anonymously.",
                    sid,
                    self.namespace,
                )
            else:
                try:
                    current_user = await check_token_against_guards(
                        token_payload, guards
                    )
                except HTTPException as err:
                    auth_rejected = True
                    logger.info(
                        "🧦 Client %s is not authorized for namespace %s.",
                        sid,
                        self.namespace,
                    )
                    raise ConnectionRefusedError(
                        {
                            "error": "access",
                            "code": "authorization-failed",
                        }
                    ) from err
                except Exception as err:
                    auth_rejected = True
                    logger.exception(
                        "🧦 Authorization service failed while connecting client %s.",
                        sid,
                    )
                    raise ConnectionRefusedError(
                        {
                            "error": "connection",
                            "code": "connection-failed",
                        }
                    ) from err

                try:
                    claims = (
                        token_payload.claims
                        if isinstance(token_payload, VerifiedIdentity)
                        else token_payload
                    )
                    session_data["user_name"] = claims.get("name", "")
                    session_data["session_id"] = auth_session_id
                    if (
                        current_user is not None
                        and "Admin" in (current_user.azure_token_roles or [])
                        and join_admin_room
                    ):
                        await self.server.enter_room(
                            sid,
                            "role:Admin",
                            namespace=self.namespace,
                        )
                except Exception as err:
                    auth_rejected = True
                    logger.exception(
                        "🧦 Failed to complete the authenticated socket connection for client %s.",
                        sid,
                    )
                    raise ConnectionRefusedError(
                        {
                            "error": "connection",
                            "code": "connection-failed",
                        }
                    ) from err
                logger.info(
                    "🧦 Client authenticated to access protected namespace %s.",
                    self.namespace,
                )
        finally:
            # TBD: write tests for anonymous user access to parent resources
            if not auth_rejected:
                if parent_id:
                    if self.crud is not None:
                        # 🧦 One caller-owned session for the parent-access
                        # check and close it promptly to return the connection.
                        postgres_session = await get_async_session()
                        try:
                            async with AccessPolicyCRUD(
                                session=postgres_session
                            ) as crud:
                                access_request = AccessRequest(
                                    resource_id=UUID(parent_id),
                                    current_user=current_user,
                                    action=Action.read,
                                )
                                parent_access_granted = await crud.allows(
                                    access_request
                                )
                                if parent_access_granted:
                                    session_query_strings["parent_id"] = parent_id
                                    await self.server.enter_room(
                                        sid,
                                        f"parent:{parent_id}",
                                        namespace=self.namespace,
                                    )
                        finally:
                            await postgres_session.close()
                else:
                    await self.server.enter_room(
                        sid, UNSCOPED_ROOM, namespace=self.namespace
                    )
                await self.server.save_session(
                    sid, session_data, namespace=self.namespace
                )
                if auth_session_id is not None:
                    await self.server.enter_room(
                        sid,
                        f"auth-session:{auth_session_id}",
                        namespace=self.namespace,
                    )
        if auth_session_id is not None and token_payload is not None:
            self._schedule_authentication_expiry(sid, auth_session_id, token_payload)
        if self.callback_on_connect is not None and data_on_connect:
            await self.callback_on_connect(
                sid,
                current_user=current_user,
                request_access_data=request_access_data,
                resource_ids=resource_ids,
                parent_id=parent_id,
            )

    async def on_read(self, sid, resource_id: Optional[UUID] = None):
        """Read event for socket.io namespaces."""
        logger.info(f"🧦 Read request from client {sid} for resource {resource_id}.")
        try:
            # read event has same guards as on_connect
            # why would a user otherwise be allowed to connect,
            # if not even allowed to read anything?
            current_user = await self._get_current_user_and_check_guard(sid, "connect")
            if self.crud is None:
                return
            request_access_data = await self._get_session_query_string(
                sid, "request_access_data"
            )
            if resource_id is None:
                await self._get_all(sid, current_user, request_access_data)
                return
            async with self.crud() as crud:
                database_object = await crud.read_by_id(resource_id, current_user)
                if self.read_model is not None:
                    database_object = self.read_model.model_validate(database_object)
                if request_access_data and self.read_extended_model is not None:
                    database_object = self.read_extended_model.model_validate(
                        database_object
                    )
                    database_object = await self._attach_access_data(
                        sid, database_object, current_user, crud.session
                    )
                # Serialize while the session is alive, emit after it is released.
                object_id = database_object.id  # type: ignore[attr-defined]
                transferred_payload = database_object.model_dump(mode="json")
            if object_id not in self.server.rooms(sid, self.namespace or "/"):
                await self.server.enter_room(
                    sid,
                    f"resource:{str(object_id)}",
                    namespace=self.namespace,
                )
            await self.server.emit(
                "transferred",
                transferred_payload,
                namespace=self.namespace,
                to=sid,
            )
        except Exception as error:
            await self._handle_read_error(sid, resource_id, error)

    async def on_subscribe(  # noqa: C901
        self, sid: str, data: Dict[str, Any]
    ) -> SubscriptionResult:
        """Reconciles authorized resource-room membership for a batch."""
        raw_entity_ids = data.get("entity_ids")
        if not isinstance(raw_entity_ids, list):
            return {"error": "entity_ids must be a list."}
        if len(raw_entity_ids) > self.subscription_batch_limit:
            return {
                "error": (
                    "entity_ids exceeds the maximum batch size of "
                    f"{self.subscription_batch_limit}."
                )
            }
        cursor = data.get("cursor")
        if cursor is not None and (
            isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0
        ):
            return {"error": "cursor must be a non-negative integer."}
        if self.crud is None:
            return {"error": "No CRUD configured."}

        try:
            entity_ids = list(
                dict.fromkeys(UUID(str(value)) for value in raw_entity_ids)
            )
        except TypeError, ValueError:
            return {"error": "entity_ids must contain valid UUIDs."}

        try:
            current_user = await self._get_current_user_and_check_guard(sid, "connect")
        except (
            SocketAuthenticationExpiredError,
            SocketAuthorizationFailedError,
        ) as error:
            await self._handle_event_error(
                sid, error, context="Failed to subscribe client"
            )
            return {"subscribed": [], "rejected": []}
        async with self.crud() as crud:
            model_columns = cast(Any, crud.model)
            statement = select(model_columns.id).where(
                col(model_columns.id).in_(entity_ids)
            )
            statement = crud.policy_crud.filters_allowed(
                statement=statement,
                action=Action.read,
                model=crud.model,
                current_user=current_user,
            )
            response = await crud.session.exec(statement)
            authorized_ids = set(response.all())

        subscribed = [
            str(entity_id) for entity_id in entity_ids if entity_id in authorized_ids
        ]
        rejected = [
            str(entity_id)
            for entity_id in entity_ids
            if entity_id not in authorized_ids
        ]
        for entity_id in rejected:
            await self.server.leave_room(
                sid, f"resource:{entity_id}", namespace=self.namespace
            )
        for entity_id in subscribed:
            await self.server.enter_room(
                sid, f"resource:{entity_id}", namespace=self.namespace
            )

        session_data = await self._get_session_data(sid)
        snapshot_entity_ids = list(session_data.get("snapshot_entity_ids", []))
        reconciled_ids = set(snapshot_entity_ids)
        reconciled_ids.difference_update(rejected)
        reconciled_ids.update(subscribed)
        session_data["snapshot_entity_ids"] = sorted(reconciled_ids)
        await self.server.save_session(sid, session_data, namespace=self.namespace)

        if cursor is not None:
            await self._replay_entity_mutations(
                sid=sid,
                current_user=current_user,
                cursor=cursor,
                snapshot_entity_ids=reconciled_ids,
            )
        return {"subscribed": subscribed, "rejected": rejected}

    async def _replay_entity_mutations(
        self,
        sid: str,
        current_user: Optional[CurrentUserData],
        cursor: int,
        snapshot_entity_ids: set[str],
    ) -> None:
        """Replays authorized entity mutations after a snapshot cursor."""
        if self.crud is None:
            return

        payloads: dict[UUID, dict] = {}
        mutations = []
        async with self.crud() as crud:
            mutations = await crud.logging_crud.read_entity_mutations_after(
                cursor=cursor,
                entity_type=crud.entity_type,
            )
            active_ids = [
                mutation["entity_id"]
                for mutation in mutations
                if mutation["kind"] != "deleted"
            ]
            if active_ids:
                model_columns = cast(Any, crud.model)
                filters = [col(model_columns.id).in_(active_ids)]
                parent_id = await self._get_session_query_string(sid, "parent_id")
                relationships_by_child: dict[UUID, list] = {}
                hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
                if parent_id is not None:
                    descendant_ids = await hierarchy_crud.read_descendant_ids(
                        UUID(parent_id)
                    )
                    filters.append(col(model_columns.id).in_(descendant_ids))
                    relationships = await hierarchy_crud.read_tree_relationships(
                        current_user=current_user,
                        root_id=UUID(parent_id),
                        descendant_ids=descendant_ids,
                    )
                    for relationship in relationships:
                        relationships_by_child.setdefault(
                            relationship.child_id, []
                        ).append(relationship)
                entities = await crud.read(
                    current_user=current_user,
                    filters=filters,
                )
                entity_ids = [cast(Any, entity).id for entity in entities]
                if parent_id is None:
                    relationships_by_child = (
                        await hierarchy_crud.read_adjacent_relationships(
                            current_user=current_user, entity_ids=set(entity_ids)
                        )
                    )
                metadata = await crud.logging_crud.read_entity_metadata(entity_ids)
                access_rights = await crud.policy_crud.read_access_rights(
                    entity_ids=entity_ids,
                    model=crud.model,
                    current_user=current_user,
                )
                assert self.read_extended_model is not None
                for entity in entities:
                    entity_id = cast(Any, entity).id
                    extended = self.read_extended_model.model_validate(entity)
                    extended.creation_date = metadata.get(entity_id, {}).get(
                        "creation_date"
                    )
                    extended.last_modified_date = metadata.get(entity_id, {}).get(
                        "last_modified_date"
                    )
                    extended.access_right = access_rights.get(entity_id)
                    extended.hierarchies = relationships_by_child.get(entity_id, [])
                    payloads[entity_id] = extended.model_dump(mode="json")

        for mutation in mutations:
            entity_id = mutation["entity_id"]
            payload = payloads.get(entity_id)
            if mutation["kind"] != "deleted" and payload is not None:
                await self.server.enter_room(
                    sid, f"resource:{entity_id}", namespace=self.namespace
                )
                await self.server.emit(
                    "transferred", payload, namespace=self.namespace, to=sid
                )
            elif str(entity_id) in snapshot_entity_ids:
                await self.server.emit(
                    "deleted", str(entity_id), namespace=self.namespace, to=sid
                )

    # "submit" is communication from client to server
    async def on_submit(self, sid, data):  # noqa: C901
        """Gets data from client and issues a create or update based on id is present or not."""
        logger.info(f"🧦 Data submitted from client {sid}")
        try:
            if self.crud is not None:
                payload = data.get("payload", None)

                # Determine event name
                if "id" in payload and payload["id"][:4] != "new_":
                    event_name = "submit:update"
                else:
                    event_name = "submit:create"

                current_user = await self._get_current_user_and_check_guard(
                    sid, event_name
                )

                try:
                    database_object = None
                    if event_name == "submit:update":
                        # TBD: add handling of parent_id if present in data
                        resource_id = UUID(payload["id"])
                        # if id is present, it is an update
                        # validate data with update model
                        assert self.update_model is not None
                        object_update = self.update_model(**payload)
                        async with self.crud() as crud:
                            # TBD: Don't add hierarchies and access_policies through submit:update!
                            # They should be added through their own events "share" and "link",
                            # as they are separate resources!
                            # if crud.model.__name__ in ResourceType.list():
                            #     hierarchies = [
                            #         ResourceHierarchy(**hierarchy)
                            #         for hierarchy in hierarchies
                            #     ]
                            # elif crud.model.__name__ in IdentityType.list():
                            #     hierarchies = [
                            #         IdentityHierarchy(**hierarchy)
                            #         for hierarchy in hierarchies
                            #     ]
                            database_object = await crud.update(
                                current_user, resource_id, object_update
                            )
                            # if updating user is not in the resource room yet, add that user:
                            if (
                                database_object.id
                                not in self.server.rooms(  # type: ignore[attr-defined]
                                    sid, self.namespace or "/"
                                )
                            ):
                                await self.server.enter_room(
                                    sid,
                                    f"resource:{str(database_object.id)}",  # type: ignore[attr-defined]
                                    namespace=self.namespace,
                                )
                            # TBD: reuse from submit:create
                            # TBD: check handling of public up to here in submit:update!
                            # public = False
                            # if access_policies:
                            #     async with crud.policy_CRUD(
                            #         session=crud.session
                            #     ) as policy_crud:
                            #         for policy in access_policies:
                            #             await policy_crud.create(policy, current_user)
                            #             public = policy.public or public
                            # if hierarchies:
                            #     async with crud.hierarchy_CRUD(
                            #         session=crud.session
                            #     ) as hierarchy_crud:
                            #         for hierarchy in hierarchies:
                            #             await hierarchy_crud.create(
                            #                 hierarchy, current_user
                            #             )
                            # transfer after update is necessary for other clients,
                            # which are in the same room of this resource_id to get the updated data
                            transferred_payload = database_object.model_dump(
                                mode="json"
                            )
                            if self.read_extended_model is not None:
                                metadata = await crud.logging_crud.read_entity_metadata(
                                    [resource_id]
                                )
                                transferred_payload.update(
                                    {
                                        field: (
                                            value.isoformat()
                                            if value is not None
                                            else None
                                        )
                                        for field, value in metadata.get(
                                            resource_id, {}
                                        ).items()
                                    }
                                )
                            await self.server.emit(
                                "transferred",
                                transferred_payload,
                                namespace=self.namespace,
                                to=f"resource:{str(database_object.id)}",
                            )
                            # rooms = "public" if public else None
                            # if not rooms:
                            #     rooms = [
                            #         f"identity:{str(policy.identity_id)}"
                            #         for policy in access_policies
                            #     ]
                            #     rooms += [
                            #         f"resource:{str(hierarchy.parent_id)}"
                            #         for hierarchy in hierarchies
                            #     ]
                            #     rooms += [
                            #         f"resource:{str(hierarchy.child_id)}"
                            #         for hierarchy in hierarchies
                            #     ]
                            await self._emit_status(
                                sid,
                                {
                                    "success": "updated",
                                    "id": str(database_object.id),
                                },
                                # rooms=rooms,
                            )
                    else:
                        # if id is not present, it is a create
                        # validate data with create model
                        assert self.create_model is not None
                        create_payload = {
                            key: value for key, value in payload.items() if key != "id"
                        }
                        object_create = self.create_model(**create_payload)
                        # TBD: refactor to use the submitted hierarchies instead of parent_id?
                        raw_parent_id = data.get("parent_id")
                        parent_id = (
                            UUID(str(raw_parent_id))
                            if raw_parent_id is not None
                            else None
                        )
                        # TBD: add tests for inherit, public and public_action flags
                        # in protected resource hierarchy
                        # (There are tests for public in QuizNamespace already.)
                        inherit = data.get("inherit", False)
                        # public = data.get("public", False)
                        # public_action = data.get("public_action", Action.read)
                        access_policies = data.get("access_policies", [])
                        submitted_hierarchies = self._parse_submitted_hierarchies(
                            data.get("hierarchies") or [], payload.get("id")
                        )
                        # Rejected before the entity gets created - links need a user:
                        if submitted_hierarchies and current_user is None:
                            raise SocketAuthorizationFailedError(
                                "Authentication required."
                            )
                        public_policy = None
                        for policy in access_policies:
                            if policy.get("public", False):
                                # Raise the error already
                                # before the first access policy gets created in the database,
                                # so it's not the first one that wins.
                                if public_policy is not None:
                                    raise ValueError(
                                        "409: Only one public access policy is allowed."
                                    )
                                else:
                                    public_policy = policy
                        if public_policy is not None:
                            access_policies.remove(public_policy)

                        public = bool(public_policy)
                        public_action = (
                            public_policy.get("action", Action.read)
                            if public_policy
                            else None
                        )
                        async with self.crud() as crud:
                            # All or nothing: the entity, its access policies and its
                            # links commit together; statuses go out only afterwards.
                            async with (
                                hierarchy_transaction(crud.session, crud.hierarchy)
                                if crud.atomic_create
                                else nullcontext()
                            ):
                                database_object = await crud.create(
                                    object_create,
                                    current_user,
                                    parent_id,
                                    inherit,
                                    public,
                                    public_action,
                                    label=data.get("label"),
                                )
                                submitted_id = payload.get("id", None)
                                for idx, policy in enumerate(access_policies):
                                    policy_resource_id = policy.get("resource_id")
                                    if policy_resource_id is None or str(
                                        policy_resource_id
                                    ).startswith("new_"):
                                        policy["resource_id"] = str(database_object.id)
                                    access_policies[idx] = AccessPolicyCreate(**policy)
                                    await crud.policy_crud.create(
                                        access_policies[idx], current_user
                                    )
                                parent_link = (
                                    await self._describe_created_parent_link(
                                        crud,
                                        current_user,
                                        parent_id,
                                        database_object.id,
                                        inherit,
                                        data.get("label"),
                                    )
                                    if parent_id is not None
                                    else None
                                )
                                submitted_links = (
                                    await self._create_submitted_links(
                                        crud,
                                        current_user,
                                        database_object.id,
                                        submitted_hierarchies,
                                        parent_id,
                                    )
                                    if current_user is not None
                                    else []
                                )
                            await self.server.enter_room(
                                sid,
                                f"resource:{str(database_object.id)}",
                                namespace=self.namespace,
                            )
                            await self._emit_status(
                                sid,
                                {
                                    "success": "created",
                                    "id": str(database_object.id),
                                    "submitted_id": submitted_id,
                                },
                            )
                            # TBD: also emit to parent namespace for all parent_ids!
                            # transfer after create is necessary for other clients,
                            # so they get notified through a "linked" event.
                            if parent_link is not None:
                                await self._announce_link(sid, parent_link)
                            for link in submitted_links:
                                await self._announce_link(sid, link)
                            # Every create is announced to unscoped connections; each
                            # receiver's authorized read decides visibility.
                            await self._emit_status(
                                sid,
                                {
                                    "success": "shared",
                                    "id": str(database_object.id),
                                },
                                rooms=[UNSCOPED_ROOM],
                            )
                            # This previous implementation prevented the status to be sent to the clinet, which called [sid].
                            # await self.server.emit(
                            #     "status",
                            #     {
                            #         "success": "shared",
                            #         "id": str(database_object.id),
                            #     },
                            #     namespace=self.namespace,
                            #     to=rooms,
                            # )
                    # if database_object is not None:
                    #     await self.server.emit(
                    #         "transferred",
                    #         database_object.model_dump(mode="json"),
                    #         namespace=self.namespace,
                    #         to=sid,
                    #     )
                except Exception as error:
                    await self._handle_event_error(
                        sid, error, context="Failed to write data"
                    )
            else:
                # Distributes incoming data to all clients in the namespace
                # "transferred" is communication from server to client
                await self.server.emit(
                    "transferred",
                    data,
                    namespace=self.namespace,
                )
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to write data")

    async def on_delete(self, sid, entity_ids: str | List[str] | UUID | List[UUID]):
        """Delete event for socket.io namespaces."""
        logger.info(f"🧦 Delete request from client {sid}.")
        if self.crud is None:
            await self._emit_status(
                sid, {"error": "other", "detail": "No CRUD configured."}
            )
            return
        try:
            current_user = await self._get_current_user_and_check_guard(sid, "delete")
            ids_to_delete = entity_ids if isinstance(entity_ids, list) else [entity_ids]
            departures = []
            async with self.crud() as crud:
                hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
                for entity_id in ids_to_delete:
                    entity_uuid = (
                        UUID(entity_id) if isinstance(entity_id, str) else entity_id
                    )
                    # Read the tree before deletion removes the resource's edges.
                    ancestor_ids = await hierarchy_crud.read_ancestor_ids(entity_uuid)
                    descendant_ids = (
                        await hierarchy_crud.read_descendant_ids(entity_uuid)
                        if ancestor_ids
                        else set()
                    )
                    await crud.delete(current_user, entity_uuid)
                    if crud.model.__name__ in ResourceType.list():
                        await self.server.close_room(
                            f"resource:{str(entity_id)}", namespace=self.namespace
                        )
                    elif crud.model.__name__ in IdentityType.list():
                        await self.server.close_room(
                            f"identity:{str(entity_id)}", namespace=self.namespace
                        )
                    departures += await self._read_departures(
                        crud.session, hierarchy_crud, ancestor_ids, descendant_ids
                    )
            for entity_id in ids_to_delete:
                await self.server.emit(
                    "deleted",
                    entity_id,
                    namespace=self.namespace,
                )
                await self._emit_status(sid, {"success": "deleted", "id": entity_id})
            await self._emit_departures(departures)
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to delete item")

    async def on_share(self, sid, access_policy: Dict[str, Any]):
        """Share event for socket.io namespaces."""
        logger.info(f"🧦 Share request from client {sid}.")
        # TBD: validate the AccessPolicyCreate model!
        try:
            current_user = await self._get_current_user_and_check_guard(sid, "share")
            # 🧦 One caller-owned session for the whole share event.
            postgres_session = await get_async_session()
            try:
                if "action" not in access_policy:
                    access_policy_delete = AccessPolicyDelete(**access_policy)
                    async with AccessPolicyCRUD(session=postgres_session) as crud:
                        await crud.delete(current_user, access_policy_delete)
                    status = {
                        "success": "unshared",
                        "id": str(access_policy_delete.resource_id),
                    }
                    # Unscoped connections and current holders re-read; parent-scoped
                    # connections get the ancestor copies below.
                    await self._emit_status(
                        sid,
                        status,
                        rooms=[
                            UNSCOPED_ROOM,
                            f"resource:{str(access_policy_delete.resource_id)}",
                        ],
                    )
                    if access_policy_delete.resource_id is not None:
                        await self._emit_access_change_to_ancestors(
                            status,
                            access_policy_delete.resource_id,
                            postgres_session,
                        )
                elif (
                    "new_action" not in access_policy
                    or access_policy["action"] != access_policy["new_action"]
                ):
                    # elif "new_action" not in access_policy:
                    resource_id_value: Any = access_policy.get("resource_id")
                    if "new_action" not in access_policy:
                        access_policy_create = AccessPolicyCreate(**access_policy)
                        async with AccessPolicyCRUD(session=postgres_session) as crud:
                            await crud.create(access_policy_create, current_user)
                        resource_id_value = access_policy_create.resource_id
                    elif access_policy["action"] != access_policy["new_action"]:
                        access_policy_update = AccessPolicyUpdate(**access_policy)
                        async with AccessPolicyCRUD(session=postgres_session) as crud:
                            await crud.update(current_user, access_policy_update)
                        resource_id_value = access_policy_update.resource_id
                    status = {
                        "success": "shared",
                        "id": str(resource_id_value),
                    }
                    # Routed like `unshared`; each receiver's authorized read
                    # decides visibility.
                    await self._emit_status(
                        sid,
                        status,
                        rooms=[UNSCOPED_ROOM, f"resource:{str(resource_id_value)}"],
                    )
                    await self._emit_access_change_to_ancestors(
                        status,
                        UUID(str(resource_id_value)),
                        postgres_session,
                    )
            finally:
                await postgres_session.close()
            # elif access_policy["action"] != access_policy["new_action"]:
            #     access_policy = AccessPolicyUpdate(**access_policy)
            #     async with AccessPolicyCRUD() as crud:
            #         await crud.update(current_user, access_policy)
            #     await self._emit_status(
            #         sid,
            #         {
            #             "success": "shared",
            #             "id": str(access_policy.resource_id),
            #         },
            #         rooms=[f"identity:{str(access_policy.identity_id)}"],
            #     )
        except Exception as error:
            await self._handle_event_error(
                sid, error, context="Failed to update access"
            )

    #     try:
    #         async with self.crud() as crud:
    #             await crud.check_identifier_type_link(access_policy.resource_id)
    #             current_user = await self._get_current_user_and_check_guard(
    #                 sid, "share"
    #             )
    #             async with AccessPolicyCRUD() as crud:
    #                 await crud.create(access_policy, current_user)
    #         await self._emit_status(
    #             sid,
    #             {
    #                 "success": "shared",
    #                 "resource_id": access_policy.resource_id,
    #                 "identity_id": access_policy.identity_id,
    #                 "action": access_policy.action,
    #                 "public": access_policy.public,
    #             },
    #         )
    #     except Exception as error:
    #         logger.error(f"🧦 Failed to share item for client {sid}.")
    #         print(error)
    #         await self._emit_status(sid, {"error": "other", "detail": str(error)})

    async def on_link(self, sid, hierarchy: Dict[str, Any]):
        """Link event for socket.io namespaces."""
        logger.info(f"🧦 Link request from client {sid}.")
        if self.crud is None:
            await self._emit_status(
                sid, {"error": "other", "detail": "No CRUD configured."}
            )
            return
        try:
            hierarchy_obj = BaseHierarchyCreate(**hierarchy)
            current_user = await self._get_current_user_and_check_guard(
                sid, "submit:create"
            )
            if current_user is None:
                raise SocketAuthorizationFailedError("Authentication required.")
            async with self.crud() as crud:
                link = await self._create_link(
                    crud,
                    current_user,
                    hierarchy_obj.parent_id,
                    hierarchy_obj.child_id,
                    hierarchy_obj.inherit,
                    hierarchy_obj.label,
                )
            await self._announce_link(sid, link)
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to link item")

    async def on_changelink(self, sid, hierarchy: Dict[str, Any]):
        """Update authorized relationship metadata without changing content."""
        if self.crud is None:
            await self._emit_status(
                sid, {"error": "other", "detail": "No CRUD configured."}
            )
            return
        try:
            current_user = await self._get_current_user_and_check_guard(
                sid, "submit:update"
            )
            parent_id, child_id = UUID(hierarchy["parent_id"]), UUID(
                hierarchy["child_id"]
            )
            changes = {"parent_id": parent_id, "child_id": child_id}
            if hierarchy.get("inherit") is not None:
                changes["inherit"] = hierarchy["inherit"]
            if "label" in hierarchy:
                changes["label"] = hierarchy["label"]
            hierarchy_update = BaseHierarchyUpdate.model_validate(changes)
            async with self.crud() as crud:
                hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
                edge = await hierarchy_crud.update(
                    current_user,
                    hierarchy_update,
                )
                parent_type, child_type = await self._get_relationship_types(
                    crud.session, parent_id, child_id
                )
                ancestor_ids = await hierarchy_crud.read_ancestor_ids(parent_id)
            status = {
                "success": "link-updated",
                "id": str(child_id),
                **edge.model_dump(mode="json"),
            }
            await self._emit_relationship_status(
                sid,
                status,
                parent_type,
                [f"resource:{child_id}", f"parent:{parent_id}"],
                child_type,
                ancestor_ids,
            )
        except Exception as error:
            await self._handle_event_error(
                sid, error, context="Failed to update relationship"
            )

    async def on_move(
        self,
        sid: str,
        data: object = None,
    ) -> None:
        """Reorder a resource child among the siblings of one parent."""
        try:
            current_user = await self._get_current_user_and_check_guard(
                sid, "submit:update"
            )
            if current_user is None:
                raise SocketAuthorizationFailedError("Authentication required.")
            try:
                move = ResourceHierarchyMove.model_validate(data)
            except ValidationError as error:
                raise HTTPException(
                    status_code=400,
                    detail="Move requires valid parent_id, child_id, and position, and a valid other_child_id if supplied.",
                ) from error
            if self.crud is None:
                raise HTTPException(status_code=400, detail="No CRUD configured.")
            async with self.crud() as crud:
                hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
                if not isinstance(hierarchy_crud, ResourceHierarchyCRUD):
                    raise HTTPException(
                        status_code=400,
                        detail="Reordering is not supported for this hierarchy.",
                    )
                changed_ids = await hierarchy_crud.reorder_children(
                    current_user,
                    move.parent_id,
                    move.child_id,
                    move.position,
                    move.other_child_id,
                )
                affected_namespaces = (
                    await self._read_namespaces(
                        crud.session, {move.parent_id, *changed_ids}
                    )
                    if changed_ids
                    else {}
                )
            # Each room sees only its own resource; the follow-up read authorizes edges.
            sender_notified = False
            for entity_id, namespace in affected_namespaces.items():
                receivers = [f"resource:{entity_id}"]
                if entity_id == move.child_id and namespace == self.namespace:
                    receivers.append(sid)
                    sender_notified = True
                await self.server.emit(
                    "status",
                    {"success": "moved", "id": str(entity_id)},
                    namespace=namespace,
                    to=receivers,
                )
            if not sender_notified:
                await self.server.emit(
                    "status",
                    {"success": "moved", "id": str(move.child_id)},
                    namespace=self.namespace,
                    to=[sid],
                )
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to move item")

    # TBD: write tests for this:
    async def on_unlink(self, sid, hierarchy: Dict[str, Any]):
        """Unlink event for socket.io namespaces."""
        logger.info(f"🧦 Unlink request from client {sid}.")
        if self.crud is None:
            await self._emit_status(
                sid, {"error": "other", "detail": "No CRUD configured."}
            )
            return
        try:
            hierarchy_obj = BaseHierarchyCreate(**hierarchy)
            current_user = await self._get_current_user_and_check_guard(
                sid, "submit:update"
            )
            async with self.crud() as crud:
                # await crud.remove_child_from_parent(
                #     hierarchy_obj.child_id, hierarchy_obj.parent_id, current_user
                # )
                hierarchy_CRUD = crud.hierarchy_CRUD(session=crud.session)
                ancestor_ids = await hierarchy_CRUD.read_ancestor_ids(
                    hierarchy_obj.parent_id
                )
                await hierarchy_CRUD.delete(
                    current_user, hierarchy_obj.parent_id, hierarchy_obj.child_id
                )
                parent_type, child_type = await self._get_relationship_types(
                    crud.session, hierarchy_obj.parent_id, hierarchy_obj.child_id
                )
                moved_ids = await hierarchy_CRUD.read_descendant_ids(
                    hierarchy_obj.child_id
                )
                departures = await self._read_departures(
                    crud.session,
                    hierarchy_CRUD,
                    ancestor_ids | {hierarchy_obj.parent_id},
                    moved_ids | {hierarchy_obj.child_id},
                )
            status = {
                "success": "unlinked",
                "id": str(hierarchy_obj.child_id),
                "parent_id": str(hierarchy_obj.parent_id),
            }
            await self._emit_relationship_status(
                sid,
                status,
                parent_type,
                [
                    f"resource:{hierarchy_obj.child_id}",
                    f"parent:{hierarchy_obj.parent_id}",
                ],
                child_type,
                ancestor_ids,
            )
            await self._emit_departures(departures)
        except Exception as error:
            await self._handle_event_error(sid, error, context="Failed to unlink item")

    async def on_disconnect(self, sid):
        """Disconnect event for socket.io namespaces."""
        expiry_task = self._expiry_tasks.pop(sid, None)
        if expiry_task is not None and expiry_task is not asyncio.current_task():
            expiry_task.cancel()
        logger.info(f"🧦 Client with session id {sid} disconnected.")
        if self.callback_on_disconnect is not None:
            await self.callback_on_disconnect(sid)
