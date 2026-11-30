import logging
from typing import Annotated, Any, Optional, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from core.security import (
    AllowAnonymous,
    Guards,
    LinkedInGuard,
    MicrosoftGuard,
    check_token_against_guards,
    get_http_access_token_payload,
    provide_http_token_payload,
)
from core.types import CollectionInclude, CollectionSort, GuardTypes, SortDirection
from crud.presentation import PresentationCRUD
from models.presentation import (
    Presentation,
    PresentationCreate,
    PresentationExtended,
    PresentationRead,
    PresentationUpdate,
    validate_endpoint_path,
)

# from models import PresentationCreate, PresentationRead, PresentationUpdate
from .base import BaseView

logger = logging.getLogger(__name__)
router = APIRouter()

presentation_view = BaseView(PresentationCRUD)


# region Presentation


@router.post("/", status_code=201)
async def post_presentation(
    presentation: PresentationCreate,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.read", "api.write"], roles=["User"]))
    ),
) -> PresentationRead:
    """Creates a new presentation."""
    return await presentation_view.post(presentation, token_payload, guards)


@router.get("/", status_code=200)
async def get_presentations(
    response: Response,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.read"], roles=["User"]), LinkedInGuard())
    ),
) -> list[PresentationRead]:
    """Returns all presentations."""
    return await presentation_view.get(token_payload, guards, response=response)


@router.get("/snapshot", status_code=200)
async def get_presentation_entity_snapshot(
    response: Response,
    include: Annotated[list[CollectionInclude] | None, Query()] = None,
    sort: Annotated[CollectionSort | None, Query()] = None,
    direction: Annotated[SortDirection, Query()] = SortDirection.ascending,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.read"], roles=["User"]), LinkedInGuard())
    ),
) -> list[PresentationExtended]:
    """Returns an optionally enriched presentation snapshot."""
    snapshot = await presentation_view.get_entity_snapshot(
        token_payload=token_payload,
        guards=guards,
        includes=include,
        sort=sort,
        direction=direction,
        response=response,
    )
    return cast(list[PresentationExtended], snapshot.items)


get_presentation_by_id_guards = Guards(
    MicrosoftGuard(), LinkedInGuard(), AllowAnonymous()
)


@router.get("/{resource_id}", status_code=200)
async def get_presentation_by_id(
    resource_id: UUID,
    response: Response,
    hierarchies: bool = False,
    token_payload: Annotated[
        Optional[dict], Depends(provide_http_token_payload)
    ] = None,
    guards: GuardTypes = Depends(get_presentation_by_id_guards),
) -> PresentationRead:
    """Returns a presentation by resource_id."""
    return await presentation_view.get_by_id(
        resource_id,
        token_payload,
        guards=guards,
        response=response,
        hierarchies=hierarchies,
    )


get_presentation_by_path_guards = Guards(
    MicrosoftGuard(), LinkedInGuard(), AllowAnonymous()
)


@router.get("/path/{path:path}", status_code=200)
async def get_presentation_by_path(
    response: Response,
    path: str,
    hierarchies: bool = False,
    token_payload: Annotated[
        Optional[dict], Depends(provide_http_token_payload)
    ] = None,
    guards: GuardTypes = Depends(get_presentation_by_path_guards),
) -> PresentationRead:
    """Returns a presentation by path."""
    current_user = await check_token_against_guards(token_payload, guards)

    # Normalize to leading slash so "/a/b" and "a/b" resolve consistently.
    normalized_path = path if path.startswith("/") else f"/{path}"

    async with (
        PresentationCRUD() as crud,
        presentation_view.entity_response(crud, response),
    ):
        validated_path = validate_endpoint_path(normalized_path)
        presentation_path = cast(Any, getattr(Presentation, "path"))
        by_path = await crud.read(
            current_user=current_user,
            filters=[presentation_path == validated_path],
        )
        if not by_path:
            raise HTTPException(status_code=404, detail="Presentation not found.")
        if hierarchies:
            return await crud.read_with_hierarchies(by_path[0], current_user)
        return by_path[0]


@router.put("/{resource_id}", status_code=200)
async def put_presentation(
    resource_id: UUID,
    presentation: PresentationUpdate,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.read", "api.write"], roles=["User"]))
    ),
) -> PresentationRead:
    """Updates a presentation."""
    return await presentation_view.put(resource_id, presentation, token_payload, guards)


@router.delete("/{resource_id}", status_code=200)
async def delete_presentation(
    resource_id: UUID,
    token_payload=Depends(get_http_access_token_payload),
    guards: GuardTypes = Depends(
        Guards(MicrosoftGuard(scopes=["api.read", "api.write"], roles=["User"]))
    ),
) -> None:
    """Deletes a presentation."""
    return await presentation_view.delete(resource_id, token_payload, guards)


# endregion Presentation
