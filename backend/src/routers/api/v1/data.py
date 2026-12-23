from typing import Annotated
from uuid import UUID

import logging
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic_extra_types.language_code import LanguageAlpha2

from core.security import (
    AllowAnonymous,
    Guards,
    LinkedInGuard,
    MicrosoftGuard,
    check_token_against_guards,
    provide_http_token_payload,
)
from core.types import (
    Action,
    CollectionInclude,
    CollectionSort,
    GuardTypes,
    KebabCase,
    SortDirection,
)
from crud.access import ResourceHierarchyCRUD
from crud.data import FileCRUD, LinkCRUD, NumberCRUD, TextCRUD
from models.data import (
    FileCreate,
    FileExtended,
    FileRead,
    FileUpdate,
    LinkCreate,
    LinkExtended,
    LinkRead,
    LinkUpdate,
    NumberCreate,
    NumberExtended,
    NumberRead,
    NumberUpdate,
    TextCreate,
    TextExtended,
    TextRead,
    TextUpdate,
)
from routers.api.v1.base import BaseView

router = APIRouter()
logger = logging.getLogger(__name__)
text_view = BaseView(TextCRUD)
link_view = BaseView(LinkCRUD)
number_view = BaseView(NumberCRUD)
file_view = BaseView(FileCRUD)

read_guards = Guards(
    MicrosoftGuard(scopes=["api.read"]), LinkedInGuard(), AllowAnonymous()
)
write_guards = Guards(
    MicrosoftGuard(scopes=["api.read", "api.write"], roles=["User"]),
    LinkedInGuard(),
    AllowAnonymous(),
)
owner_guards = Guards(
    MicrosoftGuard(scopes=["api.read", "api.write"], roles=["User"]), LinkedInGuard()
)
Token = Annotated[dict | None, Depends(provide_http_token_payload)]
Parent = Annotated[UUID | None, Query(alias="parent-id")]
Label = Annotated[KebabCase | None, Query()]
Includes = Annotated[list[CollectionInclude] | None, Query()]
Name = Annotated[str, Query(min_length=1)]
Category = Annotated[KebabCase | None, Query()]
Language = Annotated[LanguageAlpha2 | None, Query()]


async def _collection(view, response, token_payload, guards, parent_id, label):
    current_user = await check_token_against_guards(token_payload, guards)
    async with view.crud() as crud, view.entity_response(crud, response):
        return await crud.read_labeled(current_user, parent_id, label)


async def _emit_file_transfer(
    file_row,
    created: bool = False,
    parent_id: UUID | None = None,
    inherit: bool = False,
    order: int | None = None,
    parent_namespace: str | None = None,
    ancestor_ids: set[UUID] | None = None,
) -> None:
    try:
        from core.socketio import socketio_server

        payload = FileRead.model_validate(file_row).model_dump(mode="json")
        async with file_view.crud() as crud:
            metadata = await crud.logging_crud.read_entity_metadata([file_row.id])
        dates = metadata.get(file_row.id)
        if dates is not None:
            for field in ("creation_date", "last_modified_date"):
                value = dates[field]
                payload[field] = value.isoformat() if value is not None else None
        await socketio_server.emit(
            "transferred",
            payload,
            namespace="/file",
            to=f"resource:{file_row.id}",
        )
        if created:
            await socketio_server.emit(
                "status",
                {"success": "shared", "id": str(file_row.id)},
                namespace="/file",
                to="unscoped",
            )
        if created and parent_id is not None:
            status = {
                "success": "linked",
                "id": str(file_row.id),
                "parent_id": str(parent_id),
                "inherit": inherit,
            }
            if order is not None:
                status["order"] = order
            await socketio_server.emit(
                "status",
                status,
                namespace="/file",
                to=[f"resource:{file_row.id}", f"parent:{parent_id}"],
            )
            parent_namespace = parent_namespace or "/file"
            if parent_namespace != "/file":
                await socketio_server.emit(
                    "status",
                    status,
                    namespace=parent_namespace,
                    to=f"resource:{parent_id}",
                )
            for ancestor_id in ancestor_ids or set():
                ancestor_status = {**status, "ancestor_id": str(ancestor_id)}
                for namespace in {"/file", parent_namespace}:
                    await socketio_server.emit(
                        "status",
                        ancestor_status,
                        namespace=namespace,
                        to=f"parent:{ancestor_id}",
                    )
    except Exception:
        logger.exception("File bytes were saved, but Socket.IO notification failed.")


@router.get("/text", response_model=list[TextRead])
async def get_texts(
    response: Response,
    parent_id: Parent = None,
    label: Label = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await _collection(
        text_view, response, token_payload, guards, parent_id, label
    )


@router.get("/number", response_model=list[NumberRead])
async def get_numbers(
    response: Response,
    parent_id: Parent = None,
    label: Label = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await _collection(
        number_view, response, token_payload, guards, parent_id, label
    )


@router.get("/link", response_model=list[LinkRead])
async def get_links(
    response: Response,
    parent_id: Parent = None,
    label: Label = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await _collection(
        link_view, response, token_payload, guards, parent_id, label
    )


@router.get("/file", response_model=list[FileRead])
async def get_files(
    response: Response,
    parent_id: Parent = None,
    label: Label = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await _collection(
        file_view, response, token_payload, guards, parent_id, label
    )


@router.get("/text/snapshot", response_model=list[TextExtended])
async def get_text_snapshot(
    response: Response,
    parent_id: Parent = None,
    include: Includes = None,
    sort: CollectionSort | None = None,
    direction: SortDirection = SortDirection.ascending,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    snapshot = await text_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, parent_id, response=response
    )
    return snapshot.items


@router.get("/number/snapshot", response_model=list[NumberExtended])
async def get_number_snapshot(
    response: Response,
    parent_id: Parent = None,
    include: Includes = None,
    sort: CollectionSort | None = None,
    direction: SortDirection = SortDirection.ascending,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    snapshot = await number_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, parent_id, response=response
    )
    return snapshot.items


@router.get("/link/snapshot", response_model=list[LinkExtended])
async def get_link_snapshot(
    response: Response,
    parent_id: Parent = None,
    include: Includes = None,
    sort: CollectionSort | None = None,
    direction: SortDirection = SortDirection.ascending,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    snapshot = await link_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, parent_id, response=response
    )
    return snapshot.items


@router.get("/file/snapshot", response_model=list[FileExtended])
async def get_file_snapshot(
    response: Response,
    parent_id: Parent = None,
    include: Includes = None,
    sort: CollectionSort | None = None,
    direction: SortDirection = SortDirection.ascending,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    snapshot = await file_view.get_entity_snapshot(
        token_payload, guards, include, sort, direction, parent_id, response=response
    )
    return snapshot.items


@router.get("/text/{resource_id}", response_model=TextRead)
async def get_text(
    resource_id: UUID,
    response: Response,
    hierarchies: bool = False,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await text_view.get_by_id(
        resource_id, token_payload, guards, response=response, hierarchies=hierarchies
    )


@router.get("/number/{resource_id}", response_model=NumberRead)
async def get_number(
    resource_id: UUID,
    response: Response,
    hierarchies: bool = False,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await number_view.get_by_id(
        resource_id, token_payload, guards, response=response, hierarchies=hierarchies
    )


@router.get("/link/{resource_id}", response_model=LinkRead)
async def get_link(
    resource_id: UUID,
    response: Response,
    hierarchies: bool = False,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await link_view.get_by_id(
        resource_id, token_payload, guards, response=response, hierarchies=hierarchies
    )


@router.get("/file/{resource_id}", response_model=FileRead)
async def get_file(
    resource_id: UUID,
    response: Response,
    hierarchies: bool = False,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    return await file_view.get_by_id(
        resource_id, token_payload, guards, response=response, hierarchies=hierarchies
    )


@router.post("/text", status_code=201, response_model=TextRead)
async def post_text(
    content: TextCreate,
    parent_id: Parent = None,
    label: Label = None,
    inherit: bool = False,
    public: bool = False,
    public_action: Annotated[Action | None, Query(alias="public-action")] = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await text_view.post(
        content,
        token_payload,
        guards,
        parent_id,
        inherit,
        public,
        public_action,
        label,
    )


@router.post("/number", status_code=201, response_model=NumberRead)
async def post_number(
    content: NumberCreate,
    parent_id: Parent = None,
    label: Label = None,
    inherit: bool = False,
    public: bool = False,
    public_action: Annotated[Action | None, Query(alias="public-action")] = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await number_view.post(
        content,
        token_payload,
        guards,
        parent_id,
        inherit,
        public,
        public_action,
        label,
    )


@router.post("/link", status_code=201, response_model=LinkRead)
async def post_link(
    content: LinkCreate,
    parent_id: Parent = None,
    label: Label = None,
    inherit: bool = False,
    public: bool = False,
    public_action: Annotated[Action | None, Query(alias="public-action")] = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await link_view.post(
        content,
        token_payload,
        guards,
        parent_id,
        inherit,
        public,
        public_action,
        label,
    )


@router.post("/file", status_code=201, response_model=FileRead)
async def post_file(
    request: Request,
    name: Name,
    parent_id: Parent = None,
    label: Label = None,
    inherit: bool = False,
    category: Category = None,
    language: Language = None,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    current_user = await check_token_against_guards(token_payload, guards)
    content = FileCreate(name=name, category=category, language=language)
    parent_namespace = None
    ancestor_ids = None
    hierarchy_order = None
    async with file_view.crud() as crud:
        file_row = await crud.create_upload(
            content,
            current_user,
            request.stream(),
            parent_id=parent_id,
            inherit=inherit,
            label=label,
        )
        if parent_id is not None:
            try:
                from crud.access import get_types_by_id
                from routers.socketio.v1 import registry_namespaces

                parent_type = (await get_types_by_id(crud.session, {parent_id})).get(
                    parent_id
                )
                if parent_type is not None:
                    parent_type_name = getattr(parent_type, "value", parent_type)
                    parent_namespace = registry_namespaces.get(parent_type_name)
                hierarchy_crud = ResourceHierarchyCRUD(session=crud.session)
                relationships = await hierarchy_crud.read(
                    current_user=current_user,
                    parent_id=parent_id,
                    child_id=file_row.id,
                )
                hierarchy_order = relationships[0].order if relationships else None
                ancestor_ids = await hierarchy_crud.read_ancestor_ids(parent_id)
            except Exception:
                logger.exception(
                    "File bytes were saved, but parent notification could not be prepared."
                )
    await _emit_file_transfer(
        file_row,
        created=True,
        parent_id=parent_id,
        inherit=inherit,
        order=hierarchy_order,
        parent_namespace=parent_namespace,
        ancestor_ids=ancestor_ids,
    )
    return file_row


@router.put("/text/{resource_id}", response_model=TextRead)
async def put_text(
    resource_id: UUID,
    content: TextUpdate,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await text_view.put(resource_id, content, token_payload, guards)


@router.put("/number/{resource_id}", response_model=NumberRead)
async def put_number(
    resource_id: UUID,
    content: NumberUpdate,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await number_view.put(resource_id, content, token_payload, guards)


@router.put("/link/{resource_id}", response_model=LinkRead)
async def put_link(
    resource_id: UUID,
    content: LinkUpdate,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    return await link_view.put(resource_id, content, token_payload, guards)


@router.put("/file/{resource_id}", response_model=FileRead)
async def put_file_metadata(
    resource_id: UUID,
    content: FileUpdate,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    file_row = await file_view.put(resource_id, content, token_payload, guards)
    await _emit_file_transfer(file_row)
    return file_row


@router.put("/file/{resource_id}/content", response_model=FileRead)
async def put_file_content(
    resource_id: UUID,
    request: Request,
    token_payload: Token = None,
    guards: GuardTypes = Depends(write_guards),
):
    current_user = await check_token_against_guards(token_payload, guards)
    async with file_view.crud() as crud:
        file_row = await crud.replace_upload(
            resource_id, current_user, request.stream()
        )
    await _emit_file_transfer(file_row)
    return file_row


@router.delete("/text/{resource_id}")
async def delete_text(
    resource_id: UUID,
    token_payload: Token = None,
    guards: GuardTypes = Depends(owner_guards),
):
    return await text_view.delete(resource_id, token_payload, guards)


@router.delete("/number/{resource_id}")
async def delete_number(
    resource_id: UUID,
    token_payload: Token = None,
    guards: GuardTypes = Depends(owner_guards),
):
    return await number_view.delete(resource_id, token_payload, guards)


@router.delete("/link/{resource_id}")
async def delete_link(
    resource_id: UUID,
    token_payload: Token = None,
    guards: GuardTypes = Depends(owner_guards),
):
    return await link_view.delete(resource_id, token_payload, guards)


@router.delete("/file/{resource_id}")
async def delete_file(
    resource_id: UUID,
    token_payload: Token = None,
    guards: GuardTypes = Depends(owner_guards),
):
    return await file_view.delete(resource_id, token_payload, guards)


INLINE_MEDIA_TYPES = frozenset(
    {
        "image/gif",
        "image/jpeg",
        "image/png",
        "image/webp",
    }
)


def _is_inline_media_type(media_type: str) -> bool:
    return media_type in INLINE_MEDIA_TYPES or media_type.startswith(
        ("audio/", "video/")
    )


def _if_none_match_matches(header_value: str | None, etag: str) -> bool:
    if header_value is None:
        return False
    return any(
        candidate.strip() == "*" or candidate.strip().removeprefix("W/") == etag
        for candidate in header_value.split(",")
    )


@router.get("/file/{resource_id}/content")
async def get_file_content(
    resource_id: UUID,
    request: Request,
    token_payload: Token = None,
    guards: GuardTypes = Depends(read_guards),
):
    current_user = await check_token_against_guards(token_payload, guards)
    async with file_view.crud() as crud:
        file_row, path, etag = await crud.read_content(resource_id, current_user)

    headers = {
        "Cache-Control": "private, no-cache",
        "Content-Security-Policy": "sandbox",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    if _if_none_match_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)

    return FileResponse(
        path=path,
        filename=file_row.name,
        media_type=file_row.media_type,
        content_disposition_type=(
            "inline" if _is_inline_media_type(file_row.media_type) else "attachment"
        ),
        headers=headers,
    )
