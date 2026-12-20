import logging

from core.security import Guards, MicrosoftGuard
from core.types import EventGuard
from crud.identity import GroupCRUD, UserCRUD
from models.identity import (
    GroupCreate,
    GroupExtended,
    GroupRead,
    GroupUpdate,
    MeUpdate,
    UserCreate,
    UserExtended,
    UserRead,
    UserUpdate,
)

from .base import BaseNamespace

logger = logging.getLogger(__name__)

user_guards = [
    EventGuard(
        event="connect",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.read"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="submit:create",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["Admin"])
        )(),
    ),
    EventGuard(
        event="submit:update",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="delete",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["Admin"])
        )(),
    ),
    EventGuard(
        event="share",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
]


class UserNamespace(BaseNamespace):
    """Socket.IO interface for Users."""

    def __init__(self, *args, **kwargs):
        super().__init__(
            namespace="/user",
            event_guards=user_guards,
            crud=UserCRUD,
            create_model=UserCreate,
            read_model=UserRead,
            read_extended_model=UserExtended,
            update_model=UserUpdate,
            # callback_on_connect=self.callback_on_connect,
            *args,
            **kwargs,
        )

    # # TBD: consider adding returning Me on connect to UserNamespace
    # async def callback_on_connect(self, sid, current_user=None, *args, **kwargs):
    #     """Callback on connect for returns Me."""
    #     logger.info(f"🧦 Get all data request from client {sid}.")
    #     try:
    #         me = None
    #         # The CRUD in callback_on_connect does not work with admin tokens
    #         assert self.crud is not None
    #         async with self.crud() as crud:
    #             me = await crud.read_me(current_user)
    #         await self.server.emit(
    #             "transferred",
    #             me.model_dump(mode="json"),
    #             namespace=self.namespace,
    #             to=sid,
    #         )
    #     except Exception as error:
    #         logger.error(f"Failed to current user data for client {sid}.")
    #         print(error)
    #         await self._emit_status(sid, {"error": "other", "detail": str(error)})

    async def on_read_me(self, sid):
        """Callback on connect for returns Me."""
        logger.info(f"🧦 Get all data request from client {sid}.")
        try:
            current_user = await self._get_current_user_and_check_guard(sid, "connect")
            me = None
            # The CRUD in callback_on_connect does not work with admin tokens
            assert self.crud is not None
            async with self.crud() as crud:
                me = await crud.read_me(current_user)
            await self.server.emit(
                "transferred",
                me.model_dump(mode="json"),
                namespace=self.namespace,
                to=sid,
            )
        except Exception as error:
            await self._handle_event_error(
                sid, error, context="Failed to read current user data"
            )

    async def on_update_me(self, sid, data):
        """Update Me event for socket.io namespaces."""
        logger.info(f"🧦 Update request from client {sid} for Me.")
        try:
            current_user = await self._get_current_user_and_check_guard(
                sid, "submit:update"
            )
            new_me = MeUpdate.model_validate(data)
            updated_me = None
            assert self.crud is not None
            async with self.crud() as crud:
                updated_me = await crud.update_me(current_user, new_me)
            await self.server.emit(
                "transferred",
                updated_me.model_dump(mode="json"),
                namespace=self.namespace,
                to=sid,
            )
        except Exception as error:
            await self._handle_event_error(
                sid, error, context="Failed to update current user data"
            )


group_guards = [
    EventGuard(
        event="connect",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.read"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="submit:create",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="submit:update",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="delete",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
    EventGuard(
        event="share",
        guards=Guards(
            MicrosoftGuard(scopes=["socketio", "api.write"], roles=["User"])
        )(),
    ),
]


class GroupNamespace(BaseNamespace):
    """Socket.IO interface for application groups."""

    def __init__(self, *args, **kwargs):
        super().__init__(
            namespace="/group",
            event_guards=group_guards,
            crud=GroupCRUD,
            create_model=GroupCreate,
            read_model=GroupRead,
            read_extended_model=GroupExtended,
            update_model=GroupUpdate,
            callback_on_connect=self.callback_on_connect,
            *args,
            **kwargs,
        )

    async def callback_on_connect(self, sid, *args, **kwargs):
        """Callback on connect for socket.io namespaces."""
        # trigger the read events to fetch requested groups:
        resource_ids = kwargs.pop("resource_ids", None)
        for resource_id in resource_ids or []:
            await self.on_read(sid, resource_id=resource_id)
