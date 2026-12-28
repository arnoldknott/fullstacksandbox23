import asyncio
import json
from typing import cast
from unittest.mock import AsyncMock
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, update
from sqlmodel import SQLModel, select

from core.encryption import is_encryption_envelope
from core.security import provide_http_token_payload
from core.types import Action
from crud.data import FILE_DIRECTORY, FileCRUD
from models.access import AccessPolicy, ResourceHierarchy
from models.data import File, Number, Text
from models.presentation import Presentation
from tests.utils import (
    identity_id_user2,
    token_admin_read_write,
    token_user1_read_write,
)

access_policy_table = SQLModel.metadata.tables["accesspolicy"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_link_rest_routes(async_client, app_override_provide_http_token_payload):
    parent = await async_client.post("/api/v1/text", json={"content": "parent"})
    assert parent.status_code == 201, parent.text
    parent_id = parent.json()["id"]
    created = await async_client.post(
        f"/api/v1/link?parent-id={parent_id}&label=source&inherit=true",
        json={"url": "https://example.com/original"},
    )
    assert created.status_code == 201, created.text
    link_id = created.json()["id"]
    assert created.json()["url"] == "https://example.com/original"

    lookup = await async_client.get(f"/api/v1/link?parent-id={parent_id}&label=source")
    assert lookup.status_code == 200, lookup.text
    assert [item["id"] for item in lookup.json()] == [link_id]
    assert "X-Entity-Cursor" in lookup.headers
    assert (await async_client.get("/api/v1/link?label=source")).status_code == 422
    snapshot = await async_client.get(f"/api/v1/link/snapshot?parent-id={parent_id}")
    assert snapshot.status_code == 200, snapshot.text
    assert [item["id"] for item in snapshot.json()] == [link_id]
    assert "X-Entity-Cursor" in snapshot.headers
    entity = await async_client.get(f"/api/v1/link/{link_id}?hierarchies=true")
    assert entity.status_code == 200, entity.text
    assert entity.json()["hierarchies"] == []
    assert "X-Entity-Cursor" in entity.headers
    parent_read = await async_client.get(f"/api/v1/text/{parent_id}")
    assert [item["id"] for item in parent_read.json()["link_children"]] == [link_id]
    assert "links" not in parent_read.json()

    for payload in ({"url": "invalid"}, {"url": None}, {"unexpected": True}):
        response = await async_client.put(f"/api/v1/link/{link_id}", json=payload)
        assert response.status_code == 422, response.text
    updated = await async_client.put(
        f"/api/v1/link/{link_id}", json={"url": "https://example.com/updated"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["url"] == "https://example.com/updated"
    deleted = await async_client.delete(f"/api/v1/link/{link_id}")
    assert deleted.status_code == 200, deleted.text
    assert (await async_client.get(f"/api/v1/link/{link_id}")).status_code != 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_link_rest_authorization_and_invalid_create(
    async_client, app_override_provide_http_token_payload
):
    invalid = await async_client.post("/api/v1/link", json={"url": "not-a-url"})
    assert invalid.status_code == 422, invalid.text
    created = await async_client.post(
        "/api/v1/link", json={"url": "https://example.com"}
    )
    assert created.status_code == 201, created.text
    link_id = created.json()["id"]
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: token_user1_read_write
    assert (await async_client.get(f"/api/v1/link/{link_id}")).status_code != 200
    assert (await async_client.get("/api/v1/link")).json() == []
    assert (await async_client.get("/api/v1/link/snapshot")).json() == []
    assert (
        await async_client.put(
            f"/api/v1/link/{link_id}", json={"url": "https://example.org"}
        )
    ).status_code != 200
    assert (await async_client.delete(f"/api/v1/link/{link_id}")).status_code != 200
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: None
    assert (
        await async_client.post(
            "/api/v1/link?public=true", json={"url": "https://example.com"}
        )
    ).status_code == 201
    anonymous_link = (await async_client.get("/api/v1/link")).json()[0]
    assert anonymous_link["url"] == "https://example.com"
    assert (
        await async_client.put(
            f"/api/v1/link/{anonymous_link['id']}",
            json={"url": "https://example.org"},
        )
    ).status_code != 200
    assert (await async_client.get(f"/api/v1/link/{link_id}")).status_code != 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_public_link_rest_reads_and_updates(
    async_client, app_override_provide_http_token_payload
):
    created = await async_client.post(
        "/api/v1/link?public=true&public-action=write",
        json={"url": "https://example.com"},
    )
    assert created.status_code == 201, created.text
    link_id = created.json()["id"]
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: None
    assert (await async_client.get(f"/api/v1/link/{link_id}")).status_code == 200
    assert link_id in [
        item["id"] for item in (await async_client.get("/api/v1/link")).json()
    ]
    assert link_id in [
        item["id"] for item in (await async_client.get("/api/v1/link/snapshot")).json()
    ]
    updated = await async_client.put(
        f"/api/v1/link/{link_id}", json={"url": "https://example.org"}
    )
    assert updated.status_code == 200, updated.text
    assert (await async_client.delete(f"/api/v1/link/{link_id}")).status_code != 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
@pytest.mark.parametrize("kind", ["presentation", "text", "number"])
async def test_optional_immediate_hierarchies(
    async_client, app_override_provide_http_token_payload, kind
):
    payloads = {
        "presentation": {"source": "test", "path": "/hierarchy-read-test"},
        "text": {"content": "parent"},
        "number": {"value": 1},
    }
    created = await async_client.post(
        f"/api/v1/{kind}{'/' if kind == 'presentation' else ''}",
        json=payloads[kind],
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["id"]
    urls = [f"/api/v1/{kind}/{parent_id}"]
    if kind == "presentation":
        urls.append("/api/v1/presentation/path/hierarchy-read-test")
    for url in urls:
        plain = await async_client.get(url)
        disabled = await async_client.get(f"{url}?hierarchies=false")
        enabled = await async_client.get(f"{url}?hierarchies=true")
        assert plain.status_code == disabled.status_code == enabled.status_code == 200
        assert disabled.json() == plain.json()
        assert "hierarchies" not in plain.json()
        assert enabled.json() == {**plain.json(), "hierarchies": []}
        assert int(enabled.headers["X-Entity-Cursor"]) >= int(
            plain.headers["X-Entity-Cursor"]
        )

    child = await async_client.post(
        f"/api/v1/text?parent-id={parent_id}&label=heading&inherit=true",
        json={"content": "child"},
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["id"]
    grandchild = await async_client.post(
        f"/api/v1/number?parent-id={child_id}&label=vote&inherit=true",
        json={"value": 2},
    )
    assert grandchild.status_code == 201, grandchild.text
    other_parent = await async_client.post("/api/v1/text", json={"content": "other"})
    assert other_parent.status_code == 201, other_parent.text
    linked = await async_client.post(
        f"/api/v1/access/hierarchy/{other_parent.json()['id']}/child/{child_id}"
        "?label=elsewhere"
    )
    assert linked.status_code == 201, linked.text
    for url in urls:
        plain = await async_client.get(url)
        enabled = await async_client.get(f"{url}?hierarchies=true")
        assert enabled.status_code == 200, enabled.text
        enriched = enabled.json()
        edges = enriched.pop("hierarchies")
        assert enriched == plain.json()
        assert len(edges) == 1
        assert edges[0]["parent_id"] == parent_id
        assert edges[0]["child_id"] == child_id
        assert edges[0]["label"] == "heading"
        assert edges[0]["inherit"] is True
        assert isinstance(edges[0]["order"], int)
        assert int(enabled.headers["X-Entity-Cursor"]) >= int(
            plain.headers["X-Entity-Cursor"]
        )


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["presentation", "text", "number"])
async def test_anonymous_optional_hierarchies(
    async_client,
    app_override_provide_http_token_payload,
    add_one_test_access_policy,
    get_async_test_session,
    kind,
):
    parent_model = {"presentation": Presentation, "text": Text, "number": Number}[kind]
    parent_data = {
        "presentation": {"source": "public", "path": "/public-hierarchies"},
        "text": {"content": "public"},
        "number": {"value": 1},
    }[kind]
    ids = {name: uuid4() for name in ("parent", "child", "hidden", "private-parent")}
    for name, resource_id in ids.items():
        model = parent_model if name in ("parent", "private-parent") else Text
        await add_one_test_access_policy(
            {"resource_id": str(resource_id), "public": True, "action": "read"},
            model=model,
        )
        if name in ("hidden", "private-parent"):
            policy_id = (
                await get_async_test_session.exec(
                    select(access_policy_table.c.id).where(
                        access_policy_table.c.resource_id == resource_id
                    )
                )
            ).one()
            await get_async_test_session.exec(
                delete(access_policy_table).where(access_policy_table.c.id == policy_id)
            )
        data = parent_data if model is parent_model else {"content": name}
        if name == "private-parent" and kind == "presentation":
            data = {**data, "path": "/private-hierarchies"}
        get_async_test_session.add(
            cast(type[SQLModel], model).model_validate({"id": resource_id, **data})
        )
    for child in ("child", "hidden"):
        get_async_test_session.add(
            cast(type[SQLModel], ResourceHierarchy).model_validate(
                {
                    "parent_id": ids["parent"],
                    "child_id": ids[child],
                    "label": child,
                    "inherit": False,
                    "order": 2,
                }
            )
        )
    await get_async_test_session.commit()
    urls = [f"/api/v1/{kind}/{ids['parent']}"]
    if kind == "presentation":
        urls.append("/api/v1/presentation/path/public-hierarchies")
    for url in urls:
        response = await async_client.get(f"{url}?hierarchies=true")
        assert response.status_code == 200, response.text
        edges = response.json()["hierarchies"]
        assert len(edges) == 1
        assert edges[0]["child_id"] == str(ids["child"])
        assert edges[0]["label"] == "child"
        assert edges[0]["order"] == 2
        assert edges[0]["inherit"] is False
    denied = await async_client.get(
        f"/api/v1/{kind}/{ids['private-parent']}?hierarchies=true"
    )
    assert denied.status_code in (403, 404), denied.text
    assert (
        await async_client.get(f"/api/v1/access/hierarchies?parent-id={ids['parent']}")
    ).status_code == 401


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_recursive_data_parent_labels_and_bounded_collections(
    async_client, app_override_provide_http_token_payload, get_async_test_session
):
    client = async_client
    presentation = await client.post(
        "/api/v1/presentation/", json={"source": "test", "path": None}
    )
    assert presentation.status_code == 201, presentation.text
    parent = presentation.json()["id"]
    text = await client.post(
        f"/api/v1/text?parent-id={parent}&label=heading&inherit=true",
        json={
            "content": "Question?",
            "category": "question",
            "confidential": '{"answer":42}',
        },
    )
    assert text.status_code == 201, text.text
    text_id = text.json()["id"]
    assert text.json()["language"] is None
    number = await client.post(
        f"/api/v1/number?parent-id={parent}&label=heading&inherit=true",
        json={"value": 42, "category": "question"},
    )
    assert number.status_code == 201, number.text
    number_id = number.json()["id"]
    answer = await client.post(
        f"/api/v1/text?parent-id={text_id}&label=answer&inherit=true",
        json={"content": "Answer", "language": "da"},
    )
    assert answer.status_code == 201, answer.text
    comment = await client.post(
        f"/api/v1/number?parent-id={answer.json()['id']}&inherit=true",
        json={"value": 3},
    )
    assert comment.status_code == 201, comment.text
    cross = await client.post(
        f"/api/v1/access/hierarchy/{number_id}/child/{text_id}?label=caption"
    )
    assert cross.status_code == 201, cross.text

    lookup = await client.get(f"/api/v1/text?parent-id={parent}&label=heading")
    assert lookup.status_code == 200, lookup.text
    assert [row["id"] for row in lookup.json()] == [text_id]
    assert "X-Entity-Cursor" in lookup.headers
    assert (await client.get("/api/v1/text?label=heading")).status_code == 422
    for path in (f"/api/v1/presentation/{parent}", "/api/v1/presentation/"):
        response = await client.get(path)
        assert response.status_code == 200, response.text
        data = response.json()
        item = data[0] if isinstance(data, list) else data
        assert item["text_children"][0]["confidential"] == '{"answer":42}'
        assert [child["id"] for child in item["number_children"]] == [number_id]
        assert not item["text_children"][0].get("text_children")
        assert {"texts", "numbers"}.isdisjoint(item)
        assert "hierarchies" not in item
    for path in (f"/api/v1/text/{text_id}", "/api/v1/text", "/api/v1/text/snapshot"):
        response = await client.get(path)
        assert response.status_code == 200, response.text
        items = (
            response.json() if isinstance(response.json(), list) else [response.json()]
        )
        for item in items:
            for child in item["text_children"] + item["number_children"]:
                assert not child.get("text_children")
                assert not child.get("number_children")
    loaded_number = (await client.get(f"/api/v1/number/{number_id}")).json()
    assert loaded_number["text_children"][0]["confidential"] == '{"answer":42}'
    assert "hierarchies" not in loaded_number
    collection = (await client.get("/api/v1/text")).json()
    by_id = {item["id"]: item for item in collection}
    assert [child["id"] for child in by_id[text_id]["text_children"]] == [
        answer.json()["id"]
    ]
    assert [child["id"] for child in by_id[answer.json()["id"]]["number_children"]] == [
        comment.json()["id"]
    ]
    stored = await get_async_test_session.get(Text, UUID(text_id))
    assert is_encryption_envelope(stored.confidential)

    duplicate = await client.post(
        f"/api/v1/text?parent-id={parent}&label=heading", json={"content": "duplicate"}
    )
    assert duplicate.status_code == 409, duplicate.text
    rename = await client.put(
        f"/api/v1/access/hierarchy/{parent}/child/{text_id}", json={"label": "title"}
    )
    assert rename.status_code == 200, rename.text
    assert rename.json()["inherit"] is True
    inheritance_only = await client.put(
        f"/api/v1/access/hierarchy/{parent}/child/{text_id}", json={"inherit": False}
    )
    assert inheritance_only.status_code == 200, inheritance_only.text
    assert inheritance_only.json()["inherit"] is False
    assert inheritance_only.json()["label"] == "title"
    cleared = await client.put(
        f"/api/v1/access/hierarchy/{parent}/child/{text_id}", json={"label": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["label"] is None
    assert cleared.json()["inherit"] is False
    assert (
        await client.get(f"/api/v1/text?parent-id={parent}&label=heading")
    ).json() == []
    assert (
        await client.get(f"/api/v1/text?parent-id={number_id}&label=caption")
    ).json()[0]["id"] == text_id
    cycle = await client.post(f"/api/v1/access/hierarchy/{text_id}/child/{number_id}")
    assert cycle.status_code == 409, cycle.text
    deletion = await client.delete(f"/api/v1/number/{number_id}")
    assert deletion.status_code == 200, deletion.text
    assert (await client.get(f"/api/v1/text/{text_id}")).status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
@pytest.mark.parametrize(
    "resource,payload",
    [
        ("text", {"content": "hello", "category": "Bad"}),
        ("text", {"content": "hello", "language": "dan"}),
        ("text", {"content": "hello", "label": "heading"}),
        ("text", {"content": "hello", "access_policies": []}),
        ("number", {"value": "not-a-number"}),
        ("number", {"value": "NaN"}),
        ("number", {"value": 2, "category": ""}),
    ],
)
async def test_data_rejects_invalid_input(
    async_client, app_override_provide_http_token_payload, resource, payload
):
    response = await async_client.post(f"/api/v1/{resource}", json=payload)
    assert response.status_code == 422, response.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("resource", "payload", "updated_payload"),
    [
        (
            "text",
            {"content": "answer", "confidential": "secret"},
            {"content": "updated"},
        ),
        ("number", {"value": 1}, {"value": 2}),
    ],
)
async def test_anonymous_data_defaults_public_read_and_requires_parent_connect(
    async_client,
    app_override_provide_http_token_payload,
    add_one_test_access_policy,
    get_async_test_session,
    resource,
    payload,
    updated_payload,
):
    unauthenticated = await async_client.post(f"/api/v1/{resource}", json=payload)
    assert unauthenticated.status_code == 403
    standalone = await async_client.post(
        f"/api/v1/{resource}?public=true", json=payload
    )
    assert standalone.status_code == 201, standalone.text
    assert (
        await async_client.get(f"/api/v1/{resource}/{standalone.json()['id']}")
    ).status_code == 200
    standalone_update = await async_client.put(
        f"/api/v1/{resource}/{standalone.json()['id']}", json=updated_payload
    )
    assert standalone_update.status_code == 404

    parent_id = uuid4()
    await add_one_test_access_policy(
        {"resource_id": str(parent_id), "action": "read", "public": True}, model=Text
    )
    path = f"/api/v1/{resource}?parent-id={parent_id}&public=true&public-action=write"
    assert (await async_client.post(path, json=payload)).status_code == 403
    policy_id = (
        await get_async_test_session.exec(
            select(access_policy_table.c.id).where(
                access_policy_table.c.resource_id == parent_id
            )
        )
    ).one()
    await get_async_test_session.exec(
        update(access_policy_table)
        .where(access_policy_table.c.id == policy_id)
        .values(action=Action.connect)
    )
    await get_async_test_session.commit()
    parented_read_only = await async_client.post(
        f"/api/v1/{resource}?parent-id={parent_id}&public=true", json=payload
    )
    assert parented_read_only.status_code == 201, parented_read_only.text
    assert (
        await async_client.put(
            f"/api/v1/{resource}/{parented_read_only.json()['id']}",
            json=updated_payload,
        )
    ).status_code == 404
    response = await async_client.post(path, json=payload)
    assert response.status_code == 201, response.text
    resource_id = response.json()["id"]
    if resource == "text":
        assert (await async_client.get(f"/api/v1/{resource}/{resource_id}")).json()[
            "confidential"
        ] == "secret"
    else:
        assert (await async_client.get(f"/api/v1/{resource}/{resource_id}")).json()[
            "value"
        ] == payload["value"]
    updated = await async_client.put(
        f"/api/v1/{resource}/{resource_id}", json=updated_payload
    )
    assert updated.status_code == 200, updated.text
    assert (
        await async_client.delete(f"/api/v1/{resource}/{resource_id}")
    ).status_code != 200


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
@pytest.mark.parametrize(
    "path,payload",
    [
        ("/text", {"content": "parent"}),
        ("/presentation/", {"source": "test", "path": None}),
    ],
    ids=["recursive-text", "presentation"],
)
async def test_parent_data_includes_only_accessible_children_and_labels(
    async_client,
    app_override_provide_http_token_payload,
    add_one_test_access_policy,
    get_async_test_session,
    path,
    payload,
):
    parent = await async_client.post(f"/api/v1{path}", json=payload)
    assert parent.status_code == 201, parent.text
    parent_id = UUID(parent.json()["id"])
    children = {"hidden": uuid4(), "inherited": uuid4()}
    for label, child_id in children.items():
        await add_one_test_access_policy(
            {"resource_id": str(child_id), "public": True, "action": "read"}, model=Text
        )
        policy_id = (
            await get_async_test_session.exec(
                select(access_policy_table.c.id).where(
                    access_policy_table.c.resource_id == child_id
                )
            )
        ).one()
        await get_async_test_session.exec(
            delete(access_policy_table).where(access_policy_table.c.id == policy_id)
        )
        get_async_test_session.add(
            cast(type[SQLModel], Text).model_validate(
                {"id": child_id, "content": label}
            )
        )
        get_async_test_session.add(
            cast(type[SQLModel], ResourceHierarchy).model_validate(
                {
                    "parent_id": parent_id,
                    "child_id": child_id,
                    "label": label,
                    "order": 1,
                    "inherit": label == "inherited",
                }
            )
        )
        await get_async_test_session.commit()
    response = await async_client.get(f"/api/v1{path.rstrip('/')}/{parent_id}")
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["text_children"]] == [
        str(children["inherited"])
    ]
    assert "hierarchies" not in response.json()
    enriched = await async_client.get(
        f"/api/v1{path.rstrip('/')}/{parent_id}?hierarchies=true"
    )
    assert enriched.status_code == 200, enriched.text
    assert [
        (row["child_id"], row["label"], row["order"], row["inherit"])
        for row in enriched.json()["hierarchies"]
    ] == [(str(children["inherited"]), "inherited", 1, True)]
    visible = await async_client.get(
        f"/api/v1/text?parent-id={parent_id}&label=inherited"
    )
    assert visible.status_code == 200, visible.text
    assert [row["id"] for row in visible.json()] == [str(children["inherited"])]
    assert (
        await async_client.get(f"/api/v1/text?parent-id={parent_id}&label=hidden")
    ).json() == []
    duplicate = await async_client.post(
        f"/api/v1/text?parent-id={parent_id}&label=hidden",
        json={"content": "duplicate"},
    )
    assert duplicate.status_code == 409, duplicate.text
    assert str(children["hidden"]) not in duplicate.text


# TBD: investigate if it ever can happen that a child is loaded already
# before any filters_allowed in the read operations.
# In that case a non-permitted child might get included in the response inadvertently.
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
# )
# @pytest.mark.parametrize(
#     "path,payload,parent_model,crud_type",
#     [
#         ("/text", {"content": "parent"}, Text, TextCRUD),
#         ("/number", {"value": 0}, Number, NumberCRUD),
#     ],
#     ids=["text-parent", "number-parent"],
# )
# async def test_preloaded_relationship_is_filtered_for_current_user(
#     async_client,
#     app_override_provide_http_token_payload,
#     current_test_user,
#     add_one_test_access_policy,
#     get_async_test_session,
#     path,
#     payload,
#     parent_model,
#     crud_type,
# ):
#     response = await async_client.post(f"/api/v1{path}", json=payload)
#     assert response.status_code == 201, response.text
#     parent_id = UUID(response.json()["id"])
#     children = {"hidden": uuid4(), "inherited": uuid4()}
#     for label, child_id in children.items():
#         await add_one_test_access_policy(
#             {"resource_id": str(child_id), "public": True, "action": "read"},
#             model=Number,
#         )
#         policy = (
#             await get_async_test_session.exec(
#                 select(AccessPolicy).where(AccessPolicy.resource_id == child_id)
#             )
#         ).one()
#         await get_async_test_session.delete(policy)
#         get_async_test_session.add(Number.model_validate({"id": child_id, "value": 1}))
#         get_async_test_session.add(
#             ResourceHierarchy(
#                 parent_id=parent_id,
#                 child_id=child_id,
#                 order=1 if label == "inherited" else 2,
#                 inherit=label == "inherited",
#             )
#         )
#     await get_async_test_session.commit()

#     fresh_response = await async_client.get(f"/api/v1{path}/{parent_id}")
#     assert fresh_response.status_code == 200, fresh_response.text
#     assert [row["id"] for row in fresh_response.json()["number_children"]] == [
#         str(children["inherited"])
#     ]

#     parent = (
#         await get_async_test_session.exec(
#             select(parent_model)
#             .where(parent_model.id == parent_id)
#             .options(selectinload(parent_model.number_children))
#         )
#     ).one()
#     assert {child.id for child in parent.number_children} == set(children.values())

#     crud = crud_type()
#     crud.bind_session(get_async_test_session)
#     result = await crud.read_by_id(parent_id, current_test_user)
#     assert {child.id for child in result.number_children} == {children["inherited"]}


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_concurrent_labeled_creation_is_atomic(
    async_client, app_override_provide_http_token_payload, get_async_test_session
):
    parent = await async_client.post("/api/v1/text", json={"content": "parent"})
    parent_id = parent.json()["id"]
    responses = await asyncio.gather(
        *[
            async_client.post(
                f"/api/v1/text?parent-id={parent_id}&label=answer",
                json={"content": f"answer-{index}"},
            )
            for index in range(2)
        ]
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    rows = (await get_async_test_session.exec(select(Text))).all()
    assert len(rows) == 2  # Failed submissions must not leave orphan content.
    edges = (await get_async_test_session.exec(select(ResourceHierarchy))).all()
    assert len(edges) == 1
    assert edges[0].label == "answer"
    standalone = await async_client.post(
        "/api/v1/text?label=orphan", json={"content": "invalid"}
    )
    assert standalone.status_code == 422
    assert len((await get_async_test_session.exec(select(Text))).all()) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_number_updates_metadata_and_parent_local_ordering(
    async_client, app_override_provide_http_token_payload
):
    parent = await async_client.post("/api/v1/number", json={"value": 1})
    parent_id = parent.json()["id"]
    first = await async_client.post(
        f"/api/v1/number?parent-id={parent_id}&label=first", json={"value": 2}
    )
    second = await async_client.post(
        f"/api/v1/number?parent-id={parent_id}&label=second", json={"value": 3}
    )
    first_id, second_id = first.json()["id"], second.json()["id"]
    update = await async_client.put(
        f"/api/v1/number/{first_id}", json={"value": 2.5, "category": "score"}
    )
    assert update.status_code == 200, update.text
    assert update.json()["value"] == 2.5
    assert update.json()["category"] == "score"
    for payload in (
        {"value": None},
        {"value": "NaN"},
        {"label": "not-content"},
        {"id": str(uuid4())},
    ):
        response = await async_client.put(f"/api/v1/number/{first_id}", json=payload)
        assert response.status_code == 422, response.text
    move = await async_client.post(
        f"/api/v1/access/hierarchy/{parent_id}/move/{second_id}/start"
    )
    assert move.status_code == 201, move.text
    snapshot = await async_client.get(f"/api/v1/number/snapshot?parent-id={parent_id}")
    assert snapshot.status_code == 200, snapshot.text
    assert {row["id"] for row in snapshot.json()} == {second_id, first_id}
    loaded_parent = await async_client.get(f"/api/v1/number/{parent_id}")
    assert [row["id"] for row in loaded_parent.json()["number_children"]] == [
        second_id,
        first_id,
    ]
    duplicate = await async_client.put(
        f"/api/v1/access/hierarchy/{parent_id}/child/{first_id}",
        json={"label": "second"},
    )
    assert duplicate.status_code == 409, duplicate.text
    clear = await async_client.put(
        f"/api/v1/access/hierarchy/{parent_id}/child/{first_id}",
        json={"label": None},
    )
    assert clear.status_code == 200, clear.text
    assert clear.json()["label"] is None
    bulk = await async_client.post(
        "/api/v1/access/hierarchies",
        json=[{"parent_id": second_id, "child_id": first_id, "label": "shared"}],
    )
    assert bulk.status_code == 201, bulk.text
    assert bulk.json()[0]["label"] == "shared"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_file_rest_streaming_ranges_and_hierarchy(
    async_client, app_override_provide_http_token_payload
):
    link_response = await async_client.post(
        "/api/v1/link", json={"url": "https://example.com/file-parent"}
    )
    assert link_response.status_code == 201, link_response.text
    link_id = link_response.json()["id"]

    created = await async_client.post(
        f"/api/v1/file?name=example.txt&parent-id={link_id}&label=attachment&category=source&language=en",
        content=b"original file bytes",
    )
    assert created.status_code == 201, created.text
    file_id = created.json()["id"]
    try:
        assert created.json()["name"] == "example.txt"
        assert created.json()["size"] == len(b"original file bytes")
        assert created.json()["media_type"].startswith("text/")

        parent = await async_client.get(f"/api/v1/link/{link_id}")
        assert parent.status_code == 200, parent.text
        assert [item["id"] for item in parent.json()["file_children"]] == [file_id]

        file_metadata = await async_client.get(f"/api/v1/file/{file_id}")
        assert file_metadata.status_code == 200, file_metadata.text
        assert file_metadata.json()["category"] == "source"
        collection = await async_client.get(
            f"/api/v1/file?parent-id={link_id}&label=attachment"
        )
        assert collection.status_code == 200, collection.text
        assert [item["id"] for item in collection.json()] == [file_id]
        snapshot = await async_client.get(f"/api/v1/file/snapshot?parent-id={link_id}")
        assert snapshot.status_code == 200, snapshot.text
        assert [item["id"] for item in snapshot.json()] == [file_id]

        download = await async_client.get(f"/api/v1/file/{file_id}/content")
        assert download.status_code == 200
        assert download.content == b"original file bytes"
        assert download.headers["content-disposition"].startswith("attachment;")
        assert download.headers["x-content-type-options"] == "nosniff"
        assert download.headers["content-security-policy"] == "sandbox"
        assert download.headers["cache-control"] == "private, no-cache"
        etag = download.headers["etag"]

        ranged = await async_client.get(
            f"/api/v1/file/{file_id}/content", headers={"Range": "bytes=1-3"}
        )
        assert ranged.status_code == 206
        assert ranged.content == b"rig"
        assert ranged.headers["content-range"] == "bytes 1-3/19"
        assert ranged.headers["accept-ranges"] == "bytes"

        not_modified = await async_client.get(
            f"/api/v1/file/{file_id}/content", headers={"If-None-Match": etag}
        )
        assert not_modified.status_code == 304

        out_of_range = await async_client.get(
            f"/api/v1/file/{file_id}/content", headers={"Range": "bytes=200-"}
        )
        assert out_of_range.status_code == 416

        replaced = await async_client.put(
            f"/api/v1/file/{file_id}/content", content=b"replacement bytes"
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["size"] == len(b"replacement bytes")
        assert replaced.json()["media_type"].startswith("text/")
        assert replaced.json()["media_type"] != "client/type"

        updated_download = await async_client.get(f"/api/v1/file/{file_id}/content")
        assert updated_download.content == b"replacement bytes"
        assert updated_download.headers["etag"] != etag
        modified_snapshot = await async_client.get(
            f"/api/v1/file/snapshot?parent-id={link_id}&include=last-modified-date"
        )
        assert modified_snapshot.status_code == 200, modified_snapshot.text
        assert modified_snapshot.json()[0]["last_modified_date"] is not None

        read_only_update = await async_client.put(
            f"/api/v1/file/{file_id}",
            json={"media_type": "client/type", "size": 1},
        )
        assert read_only_update.status_code == 422
    finally:
        deleted = await async_client.delete(f"/api/v1/file/{file_id}")
        assert deleted.status_code == 200, deleted.text
        assert not FileCRUD.file_path(UUID(file_id)).exists()
        await async_client.delete(f"/api/v1/link/{link_id}")


def _ebml_element(element_id: bytes, payload: bytes) -> bytes:
    return element_id + bytes([0x80 | len(payload)]) + payload


def _webm(track_types: list[int]) -> bytes:
    header = _ebml_element(
        b"\x1a\x45\xdf\xa3",
        _ebml_element(b"\x42\x86", b"\x01") + _ebml_element(b"\x42\x82", b"webm"),
    )
    tracks = _ebml_element(
        b"\x16\x54\xae\x6b",
        b"".join(
            _ebml_element(
                b"\xae",
                _ebml_element(b"\xd7", bytes([number]))
                + _ebml_element(b"\x83", bytes([track_type])),
            )
            for number, track_type in enumerate(track_types, start=1)
        ),
    )
    info = _ebml_element(b"\x15\x49\xa9\x66", _ebml_element(b"\x2a\xd7\xb1", b"\x0f"))
    # Browser recorders write the Segment with an unknown size:
    segment = b"\x18\x53\x80\x67\x01\xff\xff\xff\xff\xff\xff\xff" + info + tracks
    return header + segment + b"\x1f\x43\xb6\x75\x01\xff\xff\xff\xff\xff\xff\xff"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
@pytest.mark.parametrize(
    "track_types, media_type",
    [([2], "audio/webm"), ([1], "video/webm"), ([1, 2], "video/webm")],
)
async def test_file_webm_media_type_follows_tracks(
    async_client, app_override_provide_http_token_payload, track_types, media_type
):
    created = await async_client.post(
        "/api/v1/file?name=recording.webm", content=_webm(track_types)
    )
    assert created.status_code == 201, created.text
    file_id = created.json()["id"]
    try:
        assert created.json()["media_type"] == media_type
        replaced = await async_client.put(
            f"/api/v1/file/{file_id}/content", content=_webm([2])
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["media_type"] == "audio/webm"
    finally:
        deleted = await async_client.delete(f"/api/v1/file/{file_id}")
        assert deleted.status_code == 200, deleted.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
)
async def test_file_rejects_anonymous_and_public_writes(
    async_client, app_override_provide_http_token_payload
):
    created = await async_client.post(
        "/api/v1/file?name=private.txt", content=b"private"
    )
    assert created.status_code == 201, created.text
    file_id = created.json()["id"]

    try:
        public_write_policy = await async_client.post(
            "/api/v1/access/policy",
            json={
                "resource_id": file_id,
                "identity_id": None,
                "action": "write",
                "public": True,
            },
        )
        assert public_write_policy.status_code == 403

        public_read_policy = await async_client.post(
            "/api/v1/access/policy",
            json={
                "resource_id": file_id,
                "identity_id": None,
                "action": "read",
                "public": True,
            },
        )
        assert public_read_policy.status_code == 201, public_read_policy.text

        app_override_provide_http_token_payload.dependency_overrides[
            provide_http_token_payload
        ] = lambda: None
        anonymous_download = await async_client.get(f"/api/v1/file/{file_id}/content")
        assert anonymous_download.status_code == 200
        assert anonymous_download.content == b"private"
        anonymous_upload = await async_client.post(
            "/api/v1/file?name=anonymous.txt&public=true", content=b"not allowed"
        )
        assert anonymous_upload.status_code in (401, 403)
        anonymous_replace = await async_client.put(
            f"/api/v1/file/{file_id}/content", content=b"not allowed"
        )
        assert anonymous_replace.status_code == 403
    finally:
        app_override_provide_http_token_payload.dependency_overrides[
            provide_http_token_payload
        ] = lambda: token_admin_read_write
        deleted = await async_client.delete(f"/api/v1/file/{file_id}")
        assert deleted.status_code == 200, deleted.text


@pytest.mark.anyio
async def test_file_partial_upload_is_removed_when_stream_fails():
    file_id, attempt_id = uuid4(), uuid4()
    partial_path = FileCRUD._partial_path(file_id, attempt_id)

    async def failing_body():
        yield b"partial bytes"
        raise RuntimeError("request stream failed")

    with pytest.raises(RuntimeError, match="request stream failed"):
        await FileCRUD._write_partial(partial_path, failing_body())
    assert not partial_path.exists()


PENDING_FILE_ID = "new_upload"


def _submitted_query(**lists) -> str:
    return "&".join(
        [f"submitted-id={PENDING_FILE_ID}"]
        + [f"{name}={quote(json.dumps(value))}" for name, value in lists.items()]
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_file_upload_creates_access_policies_and_links(
    async_client, app_override_provide_http_token_payload, monkeypatch
):
    from core.socketio import socketio_server

    first = await async_client.post("/api/v1/text", json={"content": "first"})
    second = await async_client.post("/api/v1/text", json={"content": "second"})
    first_id, second_id = first.json()["id"], second.json()["id"]
    emit = AsyncMock()
    monkeypatch.setattr(socketio_server, "emit", emit)

    query = _submitted_query(
        hierarchies=[
            {"parent_id": second_id, "child_id": PENDING_FILE_ID, "label": "attachment"}
        ],
        **{
            "access-policies": [
                {"resource_id": PENDING_FILE_ID, "public": True, "action": "read"}
            ]
        },
    )
    created = await async_client.post(
        f"/api/v1/file?name=shared.txt&parent-id={first_id}&{query}",
        content=b"shared bytes",
    )
    assert created.status_code == 201, created.text
    file_id = created.json()["id"]
    try:
        for parent_id in (first_id, second_id):
            parent = await async_client.get(f"/api/v1/text/{parent_id}")
            assert [item["id"] for item in parent.json()["file_children"]] == [file_id]
        linked = {
            (call.args[1]["parent_id"], call.kwargs["namespace"]): call
            for call in emit.await_args_list
            if call.args[0] == "status"
            and call.args[1].get("success") == "linked"
            and "ancestor_id" not in call.args[1]
        }
        second_link = linked[(second_id, "/file")]
        assert second_link.args[1]["id"] == file_id
        assert second_link.args[1]["label"] == "attachment"
        assert f"parent:{second_id}" in second_link.kwargs["to"]
        assert (first_id, "/text") in linked

        app_override_provide_http_token_payload.dependency_overrides[
            provide_http_token_payload
        ] = lambda: None
        anonymous_download = await async_client.get(f"/api/v1/file/{file_id}/content")
        assert anonymous_download.status_code == 200
        assert anonymous_download.content == b"shared bytes"
    finally:
        app_override_provide_http_token_payload.dependency_overrides[
            provide_http_token_payload
        ] = lambda: token_user1_read_write
        deleted = await async_client.delete(f"/api/v1/file/{file_id}")
        assert deleted.status_code == 200, deleted.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_file_upload_is_all_or_nothing(
    async_client, app_override_provide_http_token_payload
):
    own = await async_client.post("/api/v1/text", json={"content": "own"})
    own_id = own.json()["id"]
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: token_admin_read_write
    foreign = await async_client.post("/api/v1/text", json={"content": "foreign"})
    foreign_id = foreign.json()["id"]
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: token_user1_read_write

    async def stored_state():
        async with FileCRUD() as crud:
            rows = [
                (await crud.session.exec(select(func.count()).select_from(model))).one()
                for model in (File, AccessPolicy, ResourceHierarchy)
            ]
        files = set(FILE_DIRECTORY.iterdir()) if FILE_DIRECTORY.exists() else set()
        return rows, files

    before = await stored_state()
    for query, status_code in (
        # The link to the own parent succeeds before the link to the foreign one fails:
        (
            _submitted_query(
                hierarchies=[
                    {"parent_id": own_id, "child_id": PENDING_FILE_ID},
                    {"parent_id": foreign_id, "child_id": PENDING_FILE_ID},
                ]
            ),
            403,
        ),
        # An access policy on a foreign resource is denied after the File exists:
        (
            _submitted_query(
                **{
                    "access-policies": [
                        {
                            "resource_id": foreign_id,
                            "identity_id": str(identity_id_user2),
                            "action": "read",
                        }
                    ]
                }
            ),
            403,
        ),
        (
            _submitted_query(hierarchies=[{"parent_id": own_id, "child_id": own_id}]),
            422,
        ),
        # Without `submitted-id`, no end of a hierarchy marks the new File:
        (
            "hierarchies="
            + quote(json.dumps([{"parent_id": own_id, "child_id": PENDING_FILE_ID}])),
            422,
        ),
        (
            _submitted_query(
                **{"access-policies": [{"public": True}, {"public": True}]}
            ),
            409,
        ),
        ("hierarchies=not-json", 422),
    ):
        response = await async_client.post(
            f"/api/v1/file?name=denied.txt&{query}", content=b"denied bytes"
        )
        assert response.status_code == status_code, response.text
        assert await stored_state() == before


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_text_create_without_parent_is_all_or_nothing(
    async_client, app_override_provide_http_token_payload, monkeypatch
):
    from crud.access import AccessPolicyCRUD

    create_policy = AccessPolicyCRUD.create

    async def fail_public_policy(self, policy, *args, **kwargs):
        if policy.public:
            raise RuntimeError("Public access policy could not be stored.")
        return await create_policy(self, policy, *args, **kwargs)

    monkeypatch.setattr(AccessPolicyCRUD, "create", fail_public_policy)

    async def stored_texts():
        async with FileCRUD() as crud:
            return (
                await crud.session.exec(select(func.count()).select_from(Text))
            ).one()

    before = await stored_texts()
    response = await async_client.post(
        "/api/v1/text?public=true", json={"content": "half public"}
    )
    assert response.status_code == 403, response.text
    assert await stored_texts() == before


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mocked_provide_http_token_payload", [token_user1_read_write], indirect=True
)
async def test_text_snapshot_includes_readable_hierarchies_in_both_directions(
    async_client, app_override_provide_http_token_payload
):
    parent = await async_client.post("/api/v1/text", json={"content": "parent"})
    parent_id = parent.json()["id"]
    middle = await async_client.post(
        f"/api/v1/text?parent-id={parent_id}&label=middle", json={"content": "middle"}
    )
    middle_id = middle.json()["id"]
    child = await async_client.post(
        f"/api/v1/text?parent-id={middle_id}&label=child", json={"content": "child"}
    )
    child_id = child.json()["id"]
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: token_admin_read_write
    hidden = await async_client.post(
        f"/api/v1/text?parent-id={middle_id}", json={"content": "hidden"}
    )
    assert hidden.status_code == 201, hidden.text
    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: token_user1_read_write

    without_include = await async_client.get("/api/v1/text/snapshot")
    assert without_include.status_code == 200, without_include.text
    assert not any(item.get("hierarchies") for item in without_include.json())

    snapshot = await async_client.get("/api/v1/text/snapshot?include=hierarchies")
    assert snapshot.status_code == 200, snapshot.text
    edges = {
        item["id"]: {
            (edge["parent_id"], edge["child_id"]) for edge in item["hierarchies"]
        }
        for item in snapshot.json()
    }
    assert edges == {
        parent_id: {(parent_id, middle_id)},
        middle_id: {(parent_id, middle_id), (middle_id, child_id)},
        child_id: {(middle_id, child_id)},
    }

    app_override_provide_http_token_payload.dependency_overrides[
        provide_http_token_payload
    ] = lambda: None
    anonymous = await async_client.get("/api/v1/text/snapshot?include=hierarchies")
    assert anonymous.status_code == 200, anonymous.text
    assert anonymous.json() == []
