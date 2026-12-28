from datetime import datetime
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, call
from uuid import UUID, uuid4

import pytest
from sqlmodel import func, select

from core.types import Action, IdentityType, ResourceType
from models.access import (
    AccessPolicy,
    AccessPolicyCreate,
    IdentityHierarchy,
    ResourceHierarchy,
    ResourceHierarchyRead,
)
from models.demo_resource import DemoResource, DemoResourceExtended, DemoResourceRead
from models.identity import Group
from routers.socketio.v1.base import BaseNamespace, SocketAuthorizationFailedError
from tests.utils import current_user_data_user1
from routers.socketio.v1.demo_resource import DemoResourceNamespace
from routers.socketio.v1.data import (
    FileNamespace,
    LinkNamespace,
    NumberNamespace,
    TextNamespace,
)
from crud.access import ResourceHierarchyCRUD
from crud.data import FILE_DIRECTORY, FileCRUD, LinkCRUD, NumberCRUD, TextCRUD
from crud.identity import GroupCRUD
from models.data import File, Link, Number, Text
from routers.socketio.v1.identities import GroupNamespace
from routers.socketio.v1.presentation_namespace import PresentationNamespace
from routers.socketio.v1.quiz_namespace import MessageNamespace, QuestionNamespace


@pytest.mark.anyio
@pytest.mark.parametrize(
    "namespace_type, crud_type, model, content, updated",
    [
        (
            TextNamespace,
            TextCRUD,
            Text,
            {"content": "child", "confidential": "secret"},
            {"content": "updated"},
        ),
        (NumberNamespace, NumberCRUD, Number, {"value": 2}, {"value": 3.5}),
        (
            LinkNamespace,
            LinkCRUD,
            Link,
            {"url": "https://example.com/original"},
            {"url": "https://example.com/updated"},
        ),
    ],
)
async def test_data_socket_mutations_and_parent_scoped_transfers(
    namespace_type, crud_type, model, content, updated, register_current_user
):
    user = await register_current_user()
    async with TextCRUD() as crud:
        parent = await crud.create(Text.Create(content="parent"), user)
        other_parent = await crud.create(Text.Create(content="other"), user)
    server = SimpleNamespace(
        emit=AsyncMock(),
        rooms=Mock(return_value=[]),
        enter_room=AsyncMock(),
        manager=SimpleNamespace(get_participants=Mock(return_value=[])),
        close_room=AsyncMock(),
        get_session=AsyncMock(return_value={}),
        save_session=AsyncMock(),
    )
    namespace = namespace_type(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)
    namespace._get_session_query_string = AsyncMock(return_value=None)
    assert namespace.callback_on_connect is None
    await namespace.on_submit(
        "sid",
        {
            "payload": {"id": "new_draft", **content},
            "parent_id": str(parent.id),
            "label": "answer",
            "inherit": True,
        },
    )
    statuses = [
        call.args[1] for call in server.emit.await_args_list if call.args[0] == "status"
    ]
    assert not [status for status in statuses if "error" in status], statuses
    created = next(status for status in statuses if status.get("success") == "created")
    assert created["submitted_id"] == "new_draft"
    child_id = created["id"]
    linked = [status for status in statuses if status.get("success") == "linked"]
    assert linked and all(status["label"] == "answer" for status in linked)
    server.emit.reset_mock()
    await namespace.on_submit(
        "sid",
        {"payload": {"id": "new_invalid", **content, "unexpected": True}},
    )
    assert server.emit.await_count == 1
    assert server.emit.await_args.args[1]["error"]
    server.emit.reset_mock()
    await namespace.on_submit(
        "sid", {"payload": content, "parent_id": str(parent.id), "label": "answer"}
    )
    assert server.emit.await_count == 1
    assert "409" in server.emit.await_args.args[1]["detail"]
    server.emit.reset_mock()
    await namespace.on_link(
        "sid",
        {"parent_id": str(other_parent.id), "child_id": child_id, "label": "other"},
    )
    linked = [
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[1].get("success") == "linked"
    ]
    assert linked and all(status["label"] == "other" for status in linked)
    server.emit.reset_mock()
    async with TextCRUD() as crud:
        cursor = await crud.logging_crud.read_cursor()
    await namespace.on_changelink(
        "sid", {"parent_id": str(parent.id), "child_id": child_id, "label": "renamed"}
    )
    updated_links = [
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[1].get("success") == "link-updated"
    ]
    assert updated_links and all(
        status["label"] == "renamed" for status in updated_links
    )
    await namespace.on_submit("sid", {"payload": {"id": child_id, **updated}})
    async with crud_type() as crud:
        child = await crud.read_by_id(child_id, user)
        assert all(getattr(child, key) == value for key, value in updated.items())
    parent_namespace = TextNamespace(server=server)
    parent_namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)
    parent_namespace._get_session_query_string = AsyncMock(return_value=None)
    server.emit.reset_mock()
    await parent_namespace.on_read("sid", parent.id)
    plain = next(
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred"
    )
    assert "hierarchies" not in plain
    # Metadata enrichment must not disclose the child's binding under other_parent.
    parent_namespace._get_session_query_string = AsyncMock(
        side_effect=lambda sid, name: True if name == "request_access_data" else None
    )
    server.emit.reset_mock()
    await parent_namespace.on_read("sid", parent.id)
    transferred = next(
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred"
    )
    assert len(transferred["hierarchies"]) == 1
    assert transferred["hierarchies"][0]["label"] == "renamed"
    assert transferred["hierarchies"][0]["parent_id"] == str(parent.id)
    children = (
        transferred["text_children"]
        if model is Text
        else (
            transferred["link_children"]
            if model is Link
            else transferred["number_children"]
        )
    )
    assert children[0]["id"] == child_id
    if model is Text:
        assert children[0]["confidential"] == "secret"
    # Unscoped reads with access data carry the edges to the parents as well:
    namespace._get_session_query_string = AsyncMock(
        side_effect=lambda sid, name: True if name == "request_access_data" else None
    )
    server.emit.reset_mock()
    await namespace.on_read("sid", child_id)
    child_transferred = next(
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred"
    )
    assert {
        (edge["parent_id"], edge["label"]) for edge in child_transferred["hierarchies"]
    } == {(str(parent.id), "renamed"), (str(other_parent.id), "other")}
    namespace._get_session_query_string = AsyncMock(return_value=None)
    server.emit.reset_mock()
    parent_namespace._get_session_query_string = AsyncMock(return_value=None)
    subscribed = await parent_namespace.on_subscribe(
        "sid", {"entity_ids": [str(parent.id)], "cursor": cursor}
    )
    assert subscribed.get("subscribed") == [str(parent.id)]
    replay = [
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred" and call.args[1]["id"] == str(parent.id)
    ]
    assert len(replay) == 1
    assert [
        (edge["parent_id"], edge["child_id"]) for edge in replay[0]["hierarchies"]
    ] == [(str(parent.id), child_id)]
    await namespace.on_changelink(
        "sid",
        {"parent_id": str(parent.id), "child_id": child_id, "inherit": False},
    )
    async with crud_type() as crud:
        edges = await crud.hierarchy_CRUD(session=crud.session).read(
            user, parent.id, child.id
        )
        assert edges[0].inherit is False
        assert edges[0].label == "renamed"
    await namespace.on_changelink(
        "sid",
        {"parent_id": str(parent.id), "child_id": child_id, "label": None},
    )
    async with crud_type() as crud:
        edges = await crud.hierarchy_CRUD(session=crud.session).read(
            user, parent.id, child.id
        )
        assert edges[0].inherit is False
        assert edges[0].label is None
    await namespace.on_changelink(
        "sid",
        {
            "parent_id": str(parent.id),
            "child_id": child_id,
            "inherit": True,
            "label": "restored",
        },
    )
    await namespace.on_changelink(
        "sid",
        {"parent_id": str(parent.id), "child_id": child_id, "inherit": None},
    )
    async with crud_type() as crud:
        edges = await crud.hierarchy_CRUD(session=crud.session).read(
            user, parent.id, child.id
        )
        assert edges[0].inherit is True
        assert edges[0].label == "restored"
    server.emit.reset_mock()
    await namespace.on_changelink(
        "sid",
        {"parent_id": str(parent.id), "child_id": child_id, "label": "Invalid label"},
    )
    assert server.emit.await_count == 1
    assert server.emit.await_args.args[1]["error"]
    async with crud_type() as crud:
        edges = await crud.hierarchy_CRUD(session=crud.session).read(
            user, parent.id, child.id
        )
        assert edges[0].inherit is True
        assert edges[0].label == "restored"
    await namespace.on_unlink(
        "sid", {"parent_id": str(parent.id), "child_id": child_id}
    )
    async with crud_type() as crud:
        assert (await crud.read_by_id(child_id, user)).id
    await namespace.on_delete("sid", child_id)
    assert any(call.args[0] == "deleted" for call in server.emit.await_args_list)


@pytest.mark.anyio
async def test_submit_create_links_submitted_hierarchies(register_current_user):
    admin = await register_current_user()
    user = await register_current_user(current_user_data_user1)
    async with TextCRUD() as crud:
        parent = await crud.create(Text.Create(content="parent"), user)
        child = await crud.create(Text.Create(content="child"), user)
        foreign = await crud.create(Text.Create(content="foreign"), admin)
    server = SimpleNamespace(
        emit=AsyncMock(),
        rooms=Mock(return_value=[]),
        enter_room=AsyncMock(),
        manager=SimpleNamespace(get_participants=Mock(return_value=[])),
    )
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    def statuses():
        return [
            call.args[1]
            for call in server.emit.await_args_list
            if call.args[0] == "status"
        ]

    await namespace.on_submit(
        "sid",
        {
            "payload": {"id": "new_draft", "content": "new"},
            "hierarchies": [
                {
                    "parent_id": str(parent.id),
                    "child_id": "new_draft",
                    "inherit": True,
                    "label": "up",
                },
                {"parent_id": "new_draft", "child_id": str(child.id), "label": "down"},
            ],
        },
    )
    assert not [status for status in statuses() if "error" in status], statuses()
    created = next(s for s in statuses() if s.get("success") == "created")
    new_id = created["id"]
    linked = {
        (s["parent_id"], s["id"]): s for s in statuses() if s.get("success") == "linked"
    }
    assert linked[(str(parent.id), new_id)]["label"] == "up"
    assert linked[(str(parent.id), new_id)]["inherit"] is True
    assert linked[(new_id, str(child.id))]["label"] == "down"
    assert linked[(new_id, str(child.id))]["order"] == 1
    async with ResourceHierarchyCRUD() as hierarchy_crud:
        assert await hierarchy_crud.read(
            current_user=user, parent_id=parent.id, child_id=UUID(new_id)
        )
        assert await hierarchy_crud.read(
            current_user=user, parent_id=UUID(new_id), child_id=child.id
        )

    server.emit.reset_mock()
    await namespace.on_submit(
        "sid",
        {
            "payload": {"id": "new_unrelated", "content": "new"},
            "hierarchies": [{"parent_id": str(parent.id), "child_id": str(child.id)}],
        },
    )
    assert [s for s in statuses() if "error" in s]
    assert not [s for s in statuses() if s.get("success") == "created"]

    server.emit.reset_mock()
    await namespace.on_submit(
        "sid",
        {
            "payload": {"id": "new_denied", "content": "new"},
            "hierarchies": [{"parent_id": str(foreign.id), "child_id": "new_denied"}],
        },
    )
    assert [s for s in statuses() if "error" in s]
    assert not [s for s in statuses() if s.get("success") in ("created", "linked")]


@pytest.mark.anyio
async def test_submit_create_is_all_or_nothing(register_current_user):
    admin = await register_current_user()
    user = await register_current_user(current_user_data_user1)
    async with TextCRUD() as crud:
        child = await crud.create(Text.Create(content="child"), user)
        foreign = await crud.create(Text.Create(content="foreign"), admin)
    server = SimpleNamespace(
        emit=AsyncMock(),
        rooms=Mock(return_value=[]),
        enter_room=AsyncMock(),
        manager=SimpleNamespace(get_participants=Mock(return_value=[])),
    )
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    async def row_counts():
        async with TextCRUD() as crud:
            return [
                (await crud.session.exec(select(func.count()).select_from(model))).one()
                for model in (Text, AccessPolicy, ResourceHierarchy)
            ]

    before = await row_counts()
    child_link = {"parent_id": "new_draft", "child_id": str(child.id)}
    for submission in (
        # The link to the child succeeds before the link to the parent is denied:
        {
            "hierarchies": [
                child_link,
                {"parent_id": str(foreign.id), "child_id": "new_draft"},
            ]
        },
        # The entity is created before an access policy on a foreign resource is denied:
        {
            "hierarchies": [child_link],
            "access_policies": [
                {
                    "resource_id": str(foreign.id),
                    "identity_id": str(user.user_id),
                    "action": "read",
                }
            ],
        },
    ):
        server.emit.reset_mock()
        await namespace.on_submit(
            "sid",
            {"payload": {"id": "new_draft", "content": "new"}, **submission},
        )
        statuses = [
            call.args[1]
            for call in server.emit.await_args_list
            if call.args[0] == "status"
        ]
        assert [s for s in statuses if "error" in s], statuses
        assert not [s for s in statuses if "success" in s], statuses
        server.enter_room.assert_not_awaited()
        assert await row_counts() == before


@pytest.mark.anyio
async def test_file_socket_creates_metadata_only_and_rejects_server_controlled_metadata(
    register_current_user,
):
    user = await register_current_user()
    server = SimpleNamespace(emit=AsyncMock(), enter_room=AsyncMock())
    namespace = FileNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    await namespace.on_submit("sid", {"payload": {"name": "metadata-only.txt"}})
    created = next(
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "status" and call.args[1].get("success") == "created"
    )
    file_id = created["id"]
    async with FileCRUD() as crud:
        file_row = await crud.read_by_id(file_id, user)
        assert file_row.size == 0
        assert file_row.media_type == "application/octet-stream"
        await crud.delete(user, UUID(file_id))
    assert not FileCRUD.file_path(UUID(file_id)).exists()

    for payload in (
        {"name": "metadata-only.txt", "media_type": "client/type"},
        {"name": "metadata-only.txt", "size": 1},
    ):
        server.emit.reset_mock()
        await namespace.on_submit("sid", {"payload": payload})
        assert server.emit.await_count == 1
        assert server.emit.await_args.args[1]["error"]


@pytest.mark.anyio
async def test_file_socket_submit_is_all_or_nothing(register_current_user):
    admin = await register_current_user()
    user = await register_current_user(current_user_data_user1)
    async with TextCRUD() as crud:
        foreign = await crud.create(Text.Create(content="foreign"), admin)
    server = SimpleNamespace(emit=AsyncMock(), enter_room=AsyncMock())
    namespace = FileNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    async def stored_state():
        async with FileCRUD() as crud:
            rows = (
                await crud.session.exec(select(func.count()).select_from(File))
            ).one()
        files = set(FILE_DIRECTORY.iterdir()) if FILE_DIRECTORY.exists() else set()
        return rows, files

    before = await stored_state()
    await namespace.on_submit(
        "sid",
        {
            "payload": {"id": "new_file", "name": "denied.txt"},
            "hierarchies": [{"parent_id": str(foreign.id), "child_id": "new_file"}],
        },
    )
    statuses = [
        call.args[1] for call in server.emit.await_args_list if call.args[0] == "status"
    ]
    assert [s for s in statuses if "error" in s], statuses
    assert not [s for s in statuses if "success" in s], statuses
    server.enter_room.assert_not_awaited()
    assert await stored_state() == before


@pytest.mark.anyio
async def test_link_relationship_change_replays_to_parent_scoped_link_namespace(
    register_current_user,
):
    user = await register_current_user()
    async with TextCRUD() as crud:
        parent = await crud.create(Text.Create(content="parent"), user)
    async with LinkCRUD() as crud:
        child = await crud.create(Link.Create(url="https://example.com"), user)
        cursor = await crud.logging_crud.read_cursor()

    async with TextCRUD() as crud:
        await crud.hierarchy_CRUD(session=crud.session).create(
            user, parent.id, child.id, inherit=True, label="source"
        )

    server = SimpleNamespace(
        emit=AsyncMock(),
        enter_room=AsyncMock(),
        leave_room=AsyncMock(),
        get_session=AsyncMock(return_value={}),
        save_session=AsyncMock(),
    )
    namespace = LinkNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)
    namespace._get_session_query_string = AsyncMock(
        side_effect=lambda _sid, key: str(parent.id) if key == "parent_id" else None
    )

    result = await namespace.on_subscribe(
        "sid", {"entity_ids": [str(child.id)], "cursor": cursor}
    )

    assert result == {"subscribed": [str(child.id)], "rejected": []}
    replayed = [
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred"
    ]
    assert len(replayed) == 1
    assert replayed[0]["id"] == str(child.id)
    assert replayed[0]["hierarchies"] == [
        {
            "parent_id": str(parent.id),
            "child_id": str(child.id),
            "label": "source",
            "inherit": True,
            "order": 1,
        }
    ]


@pytest.mark.anyio
async def test_move_reorders_and_notifies_only_affected_resource_rooms(
    register_current_user,
):
    user = await register_current_user()
    async with TextCRUD() as crud:
        parent = await crud.create(Text.Create(content="parent"), user)
        first = await crud.create(Text.Create(content="first"), user)
        last = await crud.create(Text.Create(content="last"), user)
    async with LinkCRUD() as crud:
        child = await crud.create(Link.Create(url="https://example.com"), user)
    async with TextCRUD() as crud:
        hierarchy = crud.hierarchy_CRUD(session=crud.session)
        for entity in (first, child, last):
            await hierarchy.create(user, parent.id, entity.id, inherit=True)

    server = SimpleNamespace(emit=AsyncMock())
    namespace = LinkNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)
    payload = {
        "parent_id": str(parent.id),
        "child_id": str(child.id),
        "position": "before",
        "other_child_id": str(first.id),
    }
    await namespace.on_move("sid", payload)
    namespace._get_current_user_and_check_guard.assert_awaited_once_with(
        "sid", "submit:update"
    )
    assert server.emit.await_count == 3
    for entity, expected_namespace, sender in (
        (parent, TextNamespace(server=server).namespace, []),
        (first, TextNamespace(server=server).namespace, []),
        (child, namespace.namespace, ["sid"]),
    ):
        server.emit.assert_any_await(
            "status",
            {"success": "moved", "id": str(entity.id)},
            namespace=expected_namespace,
            to=[f"resource:{entity.id}", *sender],
        )

    for no_op in (
        payload,
        {"parent_id": str(parent.id), "child_id": str(last.id), "position": "end"},
    ):
        server.emit.reset_mock()
        await namespace.on_move("sid", no_op)
        assert server.emit.await_args_list == [
            call(
                "status",
                {"success": "moved", "id": no_op["child_id"]},
                namespace=namespace.namespace,
                to=["sid"],
            )
        ]

    async with ResourceHierarchyCRUD() as hierarchy_crud:
        edges = await hierarchy_crud.read(user, parent_id=parent.id)
    assert {edge.child_id: edge.order for edge in edges} == {
        child.id: 1,
        first.id: 2,
        last.id: 3,
    }

    server.emit.reset_mock()
    await namespace.on_move("sid", {**payload, "other_child_id": None})
    assert server.emit.await_count == 1
    assert server.emit.await_args.args[1]["error"] == "other"

    server.emit.reset_mock()
    namespace._get_current_user_and_check_guard.side_effect = (
        SocketAuthorizationFailedError
    )
    await namespace.on_move("sid", payload)
    assert server.emit.await_count == 1
    assert server.emit.await_args.args[1] == {
        "error": "access",
        "code": "authorization-failed",
    }


@pytest.mark.anyio
async def test_group_relationship_change_replays_to_parent_scoped_group_namespace(
    register_current_user,
):
    user = await register_current_user()
    async with GroupCRUD() as crud:
        parent = await crud.create(Group.Create(name="parent"), user)
        child = await crud.create(Group.Create(name="child"), user)
        assert parent.id is not None
        assert child.id is not None
        cursor = await crud.logging_crud.read_cursor()
        await crud.hierarchy_CRUD(session=crud.session).create(
            user, parent.id, child.id, inherit=True
        )

    server = SimpleNamespace(
        emit=AsyncMock(),
        enter_room=AsyncMock(),
        leave_room=AsyncMock(),
        get_session=AsyncMock(return_value={}),
        save_session=AsyncMock(),
    )
    namespace = GroupNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)
    namespace._get_session_query_string = AsyncMock(
        side_effect=lambda _sid, key: str(parent.id) if key == "parent_id" else None
    )
    result = await namespace.on_subscribe(
        "sid", {"entity_ids": [str(child.id)], "cursor": cursor}
    )
    assert result == {"subscribed": [str(child.id)], "rejected": []}
    replayed = [
        call.args[1]
        for call in server.emit.await_args_list
        if call.args[0] == "transferred"
    ]
    assert len(replayed) == 1
    assert replayed[0]["id"] == str(child.id)
    assert replayed[0]["hierarchies"][0]["parent_id"] == str(parent.id)
    assert replayed[0]["hierarchies"][0]["child_id"] == str(child.id)


@pytest.mark.anyio
async def test_recursive_group_membership_inherits_access(register_many_current_users):
    admin, member, _, _ = register_many_current_users
    async with GroupCRUD() as crud:
        blocked_parent = await crud.create(Group.Create(name="blocked-parent"), admin)
        inheriting_parent = await crud.create(
            Group.Create(name="inheriting-parent"), admin
        )
        child = await crud.create(Group.Create(name="child"), admin)
        assert blocked_parent.id is not None
        assert inheriting_parent.id is not None
        assert child.id is not None
        await crud.hierarchy_CRUD(session=crud.session).create(
            admin, blocked_parent.id, child.id, inherit=False
        )
        await crud.hierarchy_CRUD(session=crud.session).create(
            admin, inheriting_parent.id, child.id, inherit=True
        )
        await crud.hierarchy_CRUD(session=crud.session).create(
            admin, child.id, member.user_id, inherit=True
        )
    async with TextCRUD() as crud:
        resource = await crud.create(Text.Create(content="restricted"), admin)
        await crud.policy_crud.create(
            AccessPolicyCreate(
                resource_id=resource.id,
                identity_id=blocked_parent.id,
                action=Action.read,
            ),
            admin,
        )
        assert await crud.read(current_user=member) == []
        await crud.policy_crud.create(
            AccessPolicyCreate(
                resource_id=resource.id,
                identity_id=inheriting_parent.id,
                action=Action.read,
            ),
            admin,
        )
        assert (await crud.read_by_id(resource.id, member)).id == resource.id


@pytest.mark.anyio
@pytest.mark.parametrize(
    "namespace_type", [TextNamespace, LinkNamespace, NumberNamespace]
)
async def test_anonymous_data_socket_requires_public_policy(namespace_type):
    server = SimpleNamespace(emit=AsyncMock())
    namespace = namespace_type(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=None)
    content = (
        {"content": "text"}
        if namespace_type is TextNamespace
        else (
            {"url": "https://example.com"}
            if namespace_type is LinkNamespace
            else {"value": 2}
        )
    )
    await namespace.on_submit("sid", {"payload": content})
    assert server.emit.await_count == 1
    assert server.emit.await_args.args[1]["error"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "namespace_type, content",
    [
        (TextNamespace, {"content": "public standalone text"}),
        (NumberNamespace, {"value": 2}),
        (LinkNamespace, {"url": "https://example.com"}),
    ],
)
async def test_anonymous_data_socket_defaults_public_action_to_read(
    namespace_type, content
):
    server = SimpleNamespace(
        emit=AsyncMock(),
        enter_room=AsyncMock(),
        manager=SimpleNamespace(get_participants=Mock(return_value=[])),
    )
    namespace = namespace_type(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=None)
    namespace._get_session_query_string = AsyncMock(return_value=None)

    await namespace.on_submit(
        "sid",
        {
            "payload": content,
            "access_policies": [{"public": True}],
        },
    )

    statuses = [
        call.args[1] for call in server.emit.await_args_list if call.args[0] == "status"
    ]
    assert any(status.get("success") == "created" for status in statuses), statuses
    assert not any("error" in status for status in statuses), statuses


class FakeResult:
    def __init__(self, entity_ids):
        self.entity_ids = entity_ids

    def all(self):
        return self.entity_ids


class FakeCRUD:
    authorized_ids = []
    policy_crud = SimpleNamespace(
        filters_allowed=Mock(side_effect=lambda statement, **_: statement)
    )
    session = SimpleNamespace()
    model = DemoResource

    async def __aenter__(self):
        self.session.exec = AsyncMock(return_value=FakeResult(self.authorized_ids))
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        return None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "namespace_type, hierarchy, model, entity_type",
    [
        (
            DemoResourceNamespace,
            ResourceHierarchy,
            DemoResource,
            ResourceType.demo_resource,
        ),
        (GroupNamespace, IdentityHierarchy, Group, IdentityType.group),
    ],
    ids=["resource", "identity"],
)
async def test_link_emits_cycle_conflict_without_success(
    namespace_type,
    hierarchy,
    model,
    entity_type,
    register_current_user,
    register_one_resource,
    get_async_test_session,
    monkeypatch,
):
    monkeypatch.setitem(hierarchy.relations, entity_type, [entity_type])
    current_user = await register_current_user()
    parent_id, child_id = uuid4(), uuid4()
    for node_id in (parent_id, child_id):
        await register_one_resource(node_id, model)
    session = get_async_test_session
    session.add(hierarchy(parent_id=child_id, child_id=parent_id, inherit=False))
    await session.commit()
    server = SimpleNamespace(emit=AsyncMock())
    namespace = namespace_type(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=current_user)

    await namespace.on_link(
        "sid", {"parent_id": str(parent_id), "child_id": str(child_id)}
    )

    server.emit.assert_awaited_once_with(
        "status",
        {"error": "other", "detail": "409: Hierarchy cycle detected."},
        namespace=namespace.namespace,
        to=["sid", "role:Admin"],
    )
    assert await session.get(hierarchy, (parent_id, child_id)) is None


@pytest.mark.anyio
async def test_demo_resource_namespace_has_no_connect_time_collection_replay():
    namespace = DemoResourceNamespace(server=SimpleNamespace())

    assert namespace.callback_on_connect is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query_string, data_on_connect",
    [
        ("", True),
        ("data-on-connect=true", True),
        ("data-on-connect=false", False),
        ("data-on-connect=False", False),
    ],
)
async def test_data_on_connect_controls_initial_message_collection_transfer(
    query_string, data_on_connect
):
    server: Any = SimpleNamespace(enter_room=AsyncMock(), save_session=AsyncMock())
    namespace = MessageNamespace(server=server)
    namespace._get_event_guards = Mock(
        return_value=SimpleNamespace(allows_anonymous=True)
    )
    namespace._get_all = AsyncMock()

    await namespace.on_connect("sid", {"QUERY_STRING": query_string})

    session_data = server.save_session.call_args.args[1]
    assert session_data["query_strings"]["data_on_connect"] is data_on_connect
    if data_on_connect:
        namespace._get_all.assert_awaited_once_with("sid", None, False, parent_id=None)
    else:
        namespace._get_all.assert_not_awaited()


@pytest.mark.anyio
async def test_presentation_namespace_has_no_connect_time_collection_replay():
    namespace = PresentationNamespace(server=SimpleNamespace())

    assert namespace.callback_on_connect is None


@pytest.mark.anyio
async def test_question_namespace_has_no_connect_time_collection_replay():
    namespace = QuestionNamespace(server=SimpleNamespace())

    assert namespace.callback_on_connect is None


@pytest.mark.anyio
async def test_subscribe_enters_only_access_controlled_entity_rooms():
    authorized_id = uuid4()
    rejected_id = uuid4()
    untouched_id = uuid4()
    FakeCRUD.authorized_ids = [authorized_id]
    server: Any = SimpleNamespace(
        enter_room=AsyncMock(),
        leave_room=AsyncMock(),
        get_session=AsyncMock(
            return_value={"snapshot_entity_ids": [str(rejected_id), str(untouched_id)]}
        ),
        save_session=AsyncMock(),
    )
    namespace = BaseNamespace(server=server, namespace="/test")
    namespace.crud = FakeCRUD
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=None)

    result = await namespace.on_subscribe(
        "sid", {"entity_ids": [str(authorized_id), str(rejected_id)]}
    )

    assert result == {
        "subscribed": [str(authorized_id)],
        "rejected": [str(rejected_id)],
    }
    FakeCRUD.policy_crud.filters_allowed.assert_called_once()
    assert (
        FakeCRUD.policy_crud.filters_allowed.call_args.kwargs["action"] == Action.read
    )
    server.enter_room.assert_awaited_once_with(
        "sid", f"resource:{authorized_id}", namespace="/test"
    )
    server.leave_room.assert_awaited_once_with(
        "sid", f"resource:{rejected_id}", namespace="/test"
    )
    server.save_session.assert_awaited_once_with(
        "sid",
        {"snapshot_entity_ids": sorted([str(authorized_id), str(untouched_id)])},
        namespace="/test",
    )


@pytest.mark.anyio
async def test_subscribe_rejects_oversized_batch_before_authorization():
    server: Any = SimpleNamespace(enter_room=AsyncMock())
    namespace = BaseNamespace(server=server, namespace="/test")
    namespace.crud = FakeCRUD
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=None)

    result = await namespace.on_subscribe(
        "sid",
        {"entity_ids": [str(uuid4()) for _ in range(501)]},
    )

    assert result == {"error": "entity_ids exceeds the maximum batch size of 500."}
    namespace._get_current_user_and_check_guard.assert_not_awaited()
    server.enter_room.assert_not_awaited()


@pytest.mark.anyio
async def test_subscribe_replays_cursor_after_accumulating_snapshot_batches():
    first_id = uuid4()
    final_id = uuid4()
    FakeCRUD.authorized_ids = [final_id]
    server: Any = SimpleNamespace(
        enter_room=AsyncMock(),
        get_session=AsyncMock(return_value={"snapshot_entity_ids": [str(first_id)]}),
        save_session=AsyncMock(),
    )
    namespace = BaseNamespace(server=server, namespace="/test")
    namespace.crud = FakeCRUD
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=None)
    namespace._replay_entity_mutations = AsyncMock()

    result = await namespace.on_subscribe(
        "sid",
        {"entity_ids": [str(final_id)], "cursor": 42},
    )

    assert result == {"subscribed": [str(final_id)], "rejected": []}
    namespace._replay_entity_mutations.assert_awaited_once_with(
        sid="sid",
        current_user=None,
        cursor=42,
        snapshot_entity_ids={str(first_id), str(final_id)},
    )


@pytest.mark.anyio
@pytest.mark.parametrize("parent_scoped", [False, True])
async def test_replay_emits_extended_upserts_and_snapshot_deletes(parent_scoped):
    updated_id = uuid4()
    deleted_id = uuid4()
    unrelated_id = uuid4()
    parent_id = uuid4()
    created_at = datetime(2026, 9, 5, 12, 0)
    incoming_relationship = ResourceHierarchyRead(
        parent_id=uuid4(), child_id=updated_id, inherit=False, order=0
    )
    logging_crud = SimpleNamespace(
        read_entity_mutations_after=AsyncMock(
            return_value=[
                {"cursor": 11, "entity_id": updated_id, "kind": "updated"},
                {"cursor": 12, "entity_id": deleted_id, "kind": "deleted"},
                {"cursor": 13, "entity_id": unrelated_id, "kind": "created"},
            ]
        ),
        read_entity_metadata=AsyncMock(
            return_value={
                updated_id: {
                    "creation_date": created_at,
                    "last_modified_date": created_at,
                }
            }
        ),
    )
    policy_crud = SimpleNamespace(
        read_access_rights=AsyncMock(return_value={updated_id: Action.write})
    )
    hierarchy_crud = SimpleNamespace(
        read_descendant_ids=AsyncMock(return_value={updated_id}),
        read_tree_relationships=AsyncMock(return_value=[]),
        read_adjacent_relationships=AsyncMock(
            return_value={
                updated_id: [incoming_relationship],
                unrelated_id: [],
            }
        ),
    )

    async def read_entities(*, current_user, filters):
        entities = [
            DemoResourceRead(id=updated_id, name="updated"),
            DemoResourceRead(id=unrelated_id, name="another question's answer"),
        ]
        return [
            entity
            for entity in entities
            if all(entity.id in criterion.right.value for criterion in filters)
        ]

    crud = SimpleNamespace(
        entity_type=ResourceType.demo_resource,
        logging_crud=logging_crud,
        policy_crud=policy_crud,
        hierarchy_CRUD=Mock(return_value=hierarchy_crud),
        session=SimpleNamespace(),
        model=DemoResource,
        read=AsyncMock(side_effect=read_entities),
    )

    class CRUDContext:
        async def __aenter__(self):
            return crud

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return None

    server: Any = SimpleNamespace(
        enter_room=AsyncMock(),
        emit=AsyncMock(),
        get_session=AsyncMock(
            return_value={
                "query_strings": {"parent_id": str(parent_id)} if parent_scoped else {}
            }
        ),
    )
    namespace = BaseNamespace(
        server=server,
        namespace="/test",
        read_extended_model=cast(Any, DemoResourceExtended),
    )
    namespace.crud = CRUDContext

    await namespace._replay_entity_mutations(
        sid="sid",
        current_user=None,
        cursor=10,
        snapshot_entity_ids={str(updated_id), str(deleted_id)},
    )

    expected_rooms = [call("sid", f"resource:{updated_id}", namespace="/test")]
    if parent_scoped:
        hierarchy_crud.read_descendant_ids.assert_awaited_once_with(parent_id)
        hierarchy_crud.read_tree_relationships.assert_awaited_once_with(
            current_user=None,
            root_id=parent_id,
            descendant_ids={updated_id},
        )
        hierarchy_crud.read_adjacent_relationships.assert_not_awaited()
    else:
        hierarchy_crud.read_descendant_ids.assert_not_awaited()
        hierarchy_crud.read_adjacent_relationships.assert_awaited_once_with(
            current_user=None, entity_ids={updated_id, unrelated_id}
        )
        expected_rooms.append(
            call("sid", f"resource:{unrelated_id}", namespace="/test")
        )
    assert server.enter_room.await_args_list == expected_rooms
    transferred_call, deleted_call, *remaining_calls = server.emit.await_args_list
    assert transferred_call.args[0] == "transferred"
    assert transferred_call.args[1]["id"] == str(updated_id)
    assert transferred_call.args[1]["access_right"] == "write"
    assert transferred_call.args[1]["creation_date"] == created_at.isoformat()
    assert transferred_call.kwargs == {"namespace": "/test", "to": "sid"}
    assert deleted_call == call("deleted", str(deleted_id), namespace="/test", to="sid")
    if parent_scoped:
        assert transferred_call.args[1]["hierarchies"] == []
        assert remaining_calls == []
    else:
        assert transferred_call.args[1]["hierarchies"] == [
            incoming_relationship.model_dump(mode="json")
        ]
        assert remaining_calls[0].args[0] == "transferred"
        assert remaining_calls[0].args[1]["id"] == str(unrelated_id)


class FakeRoomServer(SimpleNamespace):
    """Socket.IO server stand-in that tracks room membership."""

    def __init__(self, members: dict[str, set[str]]):
        self.members = members
        super().__init__(emit=AsyncMock())

    async def leave_room(self, sid, room, namespace=None):
        self.members.get(sid, set()).discard(room)


@pytest.mark.anyio
async def test_failed_read_leaves_resource_rooms(register_many_current_users):
    _, owner, _, _ = register_many_current_users
    missing_id = uuid4()
    server = FakeRoomServer(
        {"owner": {f"resource:{missing_id}", f"parent:{missing_id}", "keep"}}
    )
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=owner)
    namespace._get_session_query_string = AsyncMock(return_value=None)

    await namespace.on_read("owner", missing_id)

    assert server.members["owner"] == {"keep"}
    assert any(c.args[0] == "deleted" for c in server.emit.await_args_list)


@pytest.mark.anyio
async def test_guard_rejected_read_leaves_resource_rooms():
    resource_id = uuid4()
    server = FakeRoomServer(
        {"sid": {f"resource:{resource_id}", f"parent:{resource_id}", "keep"}}
    )
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(
        side_effect=SocketAuthorizationFailedError("Authorization failed.")
    )

    await namespace.on_read("sid", resource_id)

    assert server.members["sid"] == {"keep"}


@pytest.mark.anyio
async def test_cross_type_link_routes_child_rooms_to_child_namespace(
    register_current_user,
):
    user = await register_current_user()
    async with TextCRUD() as crud:
        question = await crud.create(Text.Create(content="question"), user)
        other_question = await crud.create(Text.Create(content="other question"), user)
        await crud.hierarchy_CRUD(session=crud.session).create(
            user, question.id, other_question.id, inherit=False
        )
    async with NumberCRUD() as crud:
        answer = await crud.create(Number.Create(value=1), user)
    server = SimpleNamespace(emit=AsyncMock())
    NumberNamespace(server=server)
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    await namespace.on_link(
        "sid",
        {
            "parent_id": str(other_question.id),
            "child_id": str(answer.id),
            "inherit": True,
        },
    )
    linked_calls = [
        call
        for call in server.emit.await_args_list
        if call.args[0] == "status" and call.args[1].get("success") == "linked"
    ]
    assert any(
        call.kwargs.get("namespace") == "/number"
        and f"parent:{other_question.id}" in call.kwargs["to"]
        and f"resource:{answer.id}" in call.kwargs["to"]
        for call in linked_calls
    )
    assert any(
        call.kwargs.get("namespace") == "/text"
        and f"resource:{other_question.id}" in call.kwargs["to"]
        for call in linked_calls
    )
    ancestor_status = next(
        call
        for call in linked_calls
        if call.kwargs.get("namespace") == "/number"
        and call.args[1].get("ancestor_id") == str(question.id)
    )
    assert f"parent:{question.id}" in ancestor_status.kwargs["to"]
    assert "sid" not in ancestor_status.kwargs["to"]
    assert ancestor_status.args[1]["parent_id"] == str(other_question.id)
    assert ancestor_status.args[1]["id"] == str(answer.id)

    server.emit.reset_mock()
    await namespace.on_unlink(
        "sid", {"parent_id": str(other_question.id), "child_id": str(answer.id)}
    )
    unlink_calls = [
        call
        for call in server.emit.await_args_list
        if call.args[0] == "status" and call.args[1].get("success") == "unlinked"
    ]
    assert any(
        call.kwargs.get("namespace") == "/number"
        and f"resource:{answer.id}" in call.kwargs["to"]
        for call in unlink_calls
    )
    assert any(
        call.kwargs.get("namespace") == "/text"
        and f"resource:{other_question.id}" in call.kwargs["to"]
        for call in unlink_calls
    )


async def _create_cross_type_tree(user) -> dict[str, Any]:
    """P→T1→N1→T2, P→T4→N5→T5, shared S under T1 and T4, detached T3→N3→T6."""
    async with TextCRUD() as crud:
        ids = {
            name: (await crud.create(Text.Create(content=name), user)).id
            for name in ["P", "T1", "T2", "T3", "T4", "T5", "T6"]
        }
    async with NumberCRUD() as crud:
        for value, name in enumerate(["N1", "N3", "N5", "S"]):
            ids[name] = (await crud.create(Number.Create(value=value), user)).id
    async with TextCRUD() as crud:
        hierarchy_crud = crud.hierarchy_CRUD(session=crud.session)
        for parent, child in [
            ("P", "T1"),
            ("T1", "N1"),
            ("N1", "T2"),
            ("P", "T4"),
            ("T4", "N5"),
            ("N5", "T5"),
            ("T1", "S"),
            ("T4", "S"),
            ("T3", "N3"),
            ("N3", "T6"),
        ]:
            await hierarchy_crud.create(user, ids[parent], ids[child], inherit=True)
    return ids


def _scoped_departures(server) -> dict[tuple[str, str], set[str]]:
    return {
        (call.kwargs["namespace"], call.args[1]): set(call.kwargs["to"])
        for call in server.emit.await_args_list
        if call.args[0] == "deleted" and "to" in call.kwargs
    }


@pytest.mark.anyio
async def test_link_announces_cross_type_subtree_to_ancestor_scopes(
    register_current_user,
):
    user = await register_current_user()
    ids = await _create_cross_type_tree(user)
    server = SimpleNamespace(emit=AsyncMock())
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    await namespace.on_link(
        "sid", {"parent_id": str(ids["T4"]), "child_id": str(ids["T3"])}
    )

    subtree_links = {
        (
            call.kwargs["namespace"],
            call.args[1]["id"],
            call.args[1]["parent_id"],
            call.args[1]["ancestor_id"],
        ): call.kwargs["to"]
        for call in server.emit.await_args_list
        if call.args[0] == "status"
        and call.args[1].get("success") == "linked"
        and call.args[1]["id"] != str(ids["T3"])
    }
    assert subtree_links == {
        (namespace_name, str(ids[child]), str(ids[parent]), str(ids[scope])): [
            f"parent:{ids[scope]}"
        ]
        for namespace_name, child, parent in [
            ("/number", "N3", "T3"),
            ("/text", "T6", "N3"),
        ]
        for scope in ["P", "T4"]
    }


@pytest.mark.anyio
async def test_unlink_departs_cross_type_subtree_but_keeps_shared_paths(
    register_current_user,
):
    user = await register_current_user()
    ids = await _create_cross_type_tree(user)
    server = SimpleNamespace(emit=AsyncMock())
    namespace = TextNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    await namespace.on_unlink(
        "sid", {"parent_id": str(ids["P"]), "child_id": str(ids["T1"])}
    )

    assert _scoped_departures(server) == {
        ("/text", str(ids["T1"])): {f"parent:{ids['P']}"},
        ("/number", str(ids["N1"])): {f"parent:{ids['P']}"},
        ("/text", str(ids["T2"])): {f"parent:{ids['P']}"},
    }


@pytest.mark.anyio
async def test_delete_departs_cross_type_descendants_from_ancestor_scopes(
    register_current_user,
):
    user = await register_current_user()
    ids = await _create_cross_type_tree(user)
    server = SimpleNamespace(emit=AsyncMock(), close_room=AsyncMock())
    namespace = NumberNamespace(server=server)
    namespace._get_current_user_and_check_guard = AsyncMock(return_value=user)

    await namespace.on_delete("sid", str(ids["N5"]))

    assert call("deleted", str(ids["N5"]), namespace="/number") in (
        server.emit.await_args_list
    )
    assert _scoped_departures(server) == {
        ("/text", str(ids["T5"])): {f"parent:{ids['T4']}", f"parent:{ids['P']}"},
    }
