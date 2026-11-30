import logging
from contextlib import asynccontextmanager

from fastapi import Response

from core.security import check_token_against_guards  # CurrentAccessToken
from core.types import CollectionSort, GuardTypes, SortDirection
from crud import register_crud

logger = logging.getLogger(__name__)


# TBD: implement rate limiting
# TBD: implement pagination
# TBD: implement sorting
# TBD: implement filtering
# TBD: implement searching
# TBD: implement caching


class BaseView:
    """Base class for all views"""

    def __init__(self, crud):
        self.crud = crud
        register_crud(crud)

    @staticmethod
    @asynccontextmanager
    async def entity_response(crud, response: Response | None):
        """Attach one handoff cursor captured before a successful entity read."""
        cursor = await crud.logging_crud.read_cursor() if response is not None else None
        yield
        if response is not None:
            response.headers["X-Entity-Cursor"] = str(cursor)

    # TBD: In a similar manner
    # - implement rate limiting
    # - implement pagination
    # - implement sorting

    async def post(
        self,
        object,
        token_payload,
        guards,
        parent_id=None,
        inherit=False,
        public=False,
        public_action=None,
        label=None,
    ):
        logger.info("POST view calls create CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            created_object = await crud.create(
                object,
                current_user,
                parent_id,
                inherit,
                public,
                public_action,
                label,
            )
            # if parent_id is not None:
            #     created_object = await crud.create(object, current_user, parent_id)
            # else:
            #     created_object = await crud.create(object, current_user)
        return created_object

    async def post_with_public_access(
        self,
        object,
        token_payload,
        guards: GuardTypes,
        parent_id=None,
        inherit=False,
    ):
        logger.info("POST view for public access calls create with public=True CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            created_object = await crud.create(
                object, current_user, parent_id, inherit, public=True
            )
        return created_object

    async def post_file(
        self,
        file,
        token_payload,
        guards: GuardTypes,
        parent_id=None,
        inherit=False,
    ):
        logger.info("POST view to upload files")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            uploaded_files_metadata = await crud.create_file(
                file, current_user, parent_id, inherit
            )
        return uploaded_files_metadata

    async def get(
        self,
        # get operation does not need a token_payload, if the resource is public
        token_payload,
        guards: GuardTypes,
        response: Response | None = None,
    ):
        logger.info("GET view to retrieve all objects from read CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud, self.entity_response(crud, response):
            objects = await crud.read(current_user)

        return objects

    async def get_entity_snapshot(
        self,
        token_payload,
        guards: GuardTypes,
        includes=None,
        sort: CollectionSort | None = None,
        direction: SortDirection = SortDirection.ascending,
        parent_id=None,
        response: Response | None = None,
    ):
        """Returns an enriched entity collection and its mutation cursor."""
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            snapshot = await crud.read_entity_snapshot(
                current_user=current_user,
                includes=set(includes or []),
                sort=sort,
                direction=direction,
                parent_id=parent_id,
            )
        if response is not None:
            response.headers["X-Entity-Cursor"] = str(snapshot.cursor)
        return snapshot

    async def get_by_id(
        self,
        id,
        token_payload,
        guards: GuardTypes,
        response: Response | None = None,
        hierarchies: bool = False,
    ):
        logger.info("GET by id view to retrieve specific object from read CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud, self.entity_response(crud, response):
            object = await crud.read_by_id(id, current_user)
            if hierarchies:
                object = await crud.read_with_hierarchies(object, current_user)
        return object

    async def get_file_by_id(
        self,
        id,
        token_payload,
        guards: GuardTypes,
    ):
        logger.info(
            "GET file by id view to retrieve specific file from disk through read CRUD"
        )
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            return await crud.read_file_by_id(id, current_user)

    async def put(
        self,
        id,
        object,
        token_payload,
        guards,
    ):
        logger.info("PUT updates a specific object through update CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            updated_object = await crud.update(current_user, id, object)
        return updated_object

    async def put_file(
        self,
        id,
        file,
        token_payload,
        guards,
    ):
        logger.info("PUT updates a specific file through update CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            updated_file = await crud.update_file(id, current_user, file)
        return updated_file

    async def put_file_metadata(
        self,
        id,
        file_metadata,
        token_payload,
        guards,
    ):
        logger.info(
            "PUT updates a specific file metadata including renaming through update CRUD"
        )
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            updated_file_metadata = await crud.update_file_metadata(
                id, current_user, file_metadata
            )
        return updated_file_metadata

    async def delete(
        self,
        id,
        token_payload,
        guards,
    ):
        logger.info("DELETE removes a specific object through delete CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            deleted_object = await crud.delete(current_user, id)
        return deleted_object

    async def delete_file(
        self,
        id,
        token_payload,
        guards,
    ):
        logger.info("DELETE removes a specific file through delete CRUD")
        current_user = await check_token_against_guards(token_payload, guards)
        async with self.crud() as crud:
            deleted_file = await crud.delete_file(id, current_user)
        return deleted_file
