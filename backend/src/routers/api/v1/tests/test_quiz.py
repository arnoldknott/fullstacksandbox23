"""Tests for Quiz, Question, Message and Numerical API endpoints."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlmodel import col, delete

from core.databases import get_async_session
from core.encryption import is_encryption_envelope
from core.types import Action
from crud.access import ResourceHierarchyCRUD
from crud.quiz import MessageCRUD, NumericalCRUD, QuestionCRUD
from models.access import AccessLog
from models.presentation import Presentation
from models.quiz import Message, Numerical, Question
from routers.api.v1.tests.base import BaseTest
from tests.utils import (
    linkedin_identity,
    token_admin,
    token_admin_read,
    token_admin_read_write,
    token_admin_write,
    token_user1_read,
    token_user1_read_write,
    token_user1_write,
)
from tests.utils_quiz import (
    many_test_messages,
    many_test_numericals,
    many_test_questions,
    message_update_data,
    numerical_update_data,
    one_test_message,
    one_test_numerical,
    one_test_question,
    question_update_data,
    wrong_test_messages,
    wrong_test_numericals,
    wrong_test_questions,
)


class TestQuestion(BaseTest):
    """Test suite for Question CRUD endpoints."""

    crud = QuestionCRUD
    model = Question
    router_path = "/api/v1/quiz/question/"
    _test_data_single = one_test_question
    _test_data_wrong = wrong_test_questions
    _test_data_many = many_test_questions
    _test_data_update = question_update_data

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [linkedin_identity], indirect=True
    )
    async def test_linkedin_reads_but_cannot_mutate_questions(
        self,
        mocked_provide_http_token_payload,
        current_user_from_azure_token,
        add_one_test_resource,
    ):
        """LinkedIn participates in reads while question writes stay Microsoft-only."""
        current_user = await current_user_from_azure_token(linkedin_identity)
        question = await add_one_test_resource(
            QuestionCRUD, one_test_question, current_user
        )

        collection = await self.async_client.get(self.router_path)
        snapshot = await self.async_client.get(f"{self.router_path}snapshot")
        by_id = await self.async_client.get(f"{self.router_path}{question.id}")
        assert collection.status_code == 200
        assert snapshot.status_code == 200
        assert by_id.status_code == 200

        created = await self.async_client.post(self.router_path, json=one_test_question)
        updated = await self.async_client.put(
            f"{self.router_path}{question.id}", json=question_update_data
        )
        deleted = await self.async_client.delete(f"{self.router_path}{question.id}")
        assert created.status_code == 401
        assert updated.status_code == 401
        assert deleted.status_code == 401

    # POST tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_post_success(
        self, test_data_single, mocked_provide_http_token_payload
    ):
        """Test POST question success."""
        await super().run_post_success(
            test_data_single, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    async def test_post_missing_auth(self, test_data_single):
        """Test POST fails without authentication."""
        await super().run_post_missing_auth(test_data_single)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_admin_write, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_post_fails_authorization(
        self, test_data_single, mocked_provide_http_token_payload
    ):
        """Test POST question fails without proper authorization."""
        await super().run_post_fails_authorization(
            test_data_single, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_post_invalid_data(
        self, test_data_wrong, mocked_provide_http_token_payload
    ):
        """Test POST question with invalid data fails."""
        await super().run_post_invalid_data(
            test_data_wrong, mocked_provide_http_token_payload
        )

    # GET tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_user1_read],
        indirect=True,
    )
    async def test_get_all_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all questions success."""
        await super().run_get_all_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write],
        indirect=True,
    )
    async def test_snapshot_filters_by_parent(
        self,
        added_resources,
        access_to_one_parent,
        mocked_provide_http_token_payload,
    ):
        """Test Question snapshots include only children of the requested parent."""
        parent_id = await access_to_one_parent(
            Presentation, mocked_provide_http_token_payload
        )
        expected_questions = await added_resources(parent_id)
        await added_resources()

        response = await self.async_client.get(
            "/api/v1/quiz/question/snapshot",
            params=[
                ("parent-id", str(parent_id)),
                ("include", "creation-date"),
                ("include", "last-modified-date"),
                ("include", "access-right"),
                ("sort", "creation-date"),
                ("direction", "desc"),
            ],
        )

        assert response.status_code == 200
        assert response.headers["X-Entity-Cursor"].isdigit()
        assert {question["id"] for question in response.json()} == {
            str(question.id) for question in expected_questions
        }

    @pytest.mark.anyio
    async def test_get_all_missing_auth(self, added_resources):
        """Test GET all fails without authentication."""
        await super().run_get_all_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin], indirect=True
    )
    async def test_get_all_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all fails without proper authorization."""
        await super().run_get_all_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_get_by_id_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET question by ID success."""
        await super().run_get_by_id_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_get_by_id_not_found(self, mocked_provide_http_token_payload):
        """Test GET by ID returns 404 for non-existent question."""
        await super().run_get_by_id_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_admin_write, token_user1_write],
        indirect=True,
    )
    async def test_get_by_id_with_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test optional-auth GET question by ID succeeds with auth and public policy."""
        await super().run_get_by_id_with_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_user1_write], indirect=True
    )
    async def test_get_by_id_with_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource
    ):
        """Test optional-auth GET question by ID returns 404 with auth and no public policy."""
        await super().run_get_by_id_with_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test optional-auth GET question by ID succeeds without auth when public policy exists."""
        await super().run_get_by_id_without_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource
    ):
        """Test optional-auth GET question by ID returns 404 without auth and no public policy."""
        await super().run_get_by_id_without_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
        )

    # PUT tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_success(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT question success."""
        await super().run_put_success(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_not_found(self, update_data, mocked_provide_http_token_payload):
        """Test PUT returns 404 for non-existent question."""
        await super().run_put_not_found(update_data, mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_put_missing_auth(self, added_resources, update_data):
        """Test PUT fails without authentication."""
        await super().run_put_missing_auth(added_resources, update_data)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_put_fails_authorization(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT question fails without proper authorization."""
        await super().run_put_fails_authorization(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_fails_invalid_data(
        self, added_resources, test_data_wrong, mocked_provide_http_token_payload
    ):
        """Test PUT question with invalid data fails."""
        await super().run_put_fails_invalid_data(
            added_resources, test_data_wrong, mocked_provide_http_token_payload
        )

    # DELETE tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE question success."""
        await super().run_delete_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_not_found(self, mocked_provide_http_token_payload):
        """Test DELETE returns 404 for non-existent question."""
        await super().run_delete_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_delete_missing_auth(self, added_resources):
        """Test DELETE fails without authentication."""
        await super().run_delete_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_delete_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE question fails without proper authorization."""
        await super().run_delete_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )


# ============================================================================
# Message (Answer) Tests
# ============================================================================


class TestMessage(BaseTest):
    """Test suite for Message CRUD endpoints."""

    crud = MessageCRUD
    model = Message
    router_path = "/api/v1/quiz/message/"
    _test_data_single = one_test_message
    _test_data_wrong = wrong_test_messages
    _test_data_many = many_test_messages
    _test_data_update = message_update_data

    # Hierarchical routing (Message requires parent Question)
    _hierarchical_router_path = "/api/v1/quiz/question/{parent_id}/message/"
    _parent_model = Question

    @pytest.mark.anyio
    @pytest.mark.parametrize("direction", ["asc", "desc"])
    @pytest.mark.parametrize("include_metadata", [True, False])
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [None, token_user1_read], indirect=True
    )
    async def test_snapshot_sorts_by_last_modified_date(
        self,
        direction,
        include_metadata,
        mocked_provide_http_token_payload,
        access_to_one_parent,
        add_many_test_resources,
        add_one_test_access_policy,
    ):
        """Sort authorized children by successful writes with stable ties and nulls last."""
        parent_id = await access_to_one_parent(Question, token_admin_read_write)
        messages = await add_many_test_resources(
            MessageCRUD,
            [{"content": f"Paragraph {index}"} for index in range(5)],
            token_admin_read_write,
            parent_id=parent_id,
        )
        for message in messages[:4]:
            await self._add_public_read_policy(message.id, add_one_test_access_policy)
        other_parent_id = await access_to_one_parent(Question, token_admin_read_write)
        other_messages = await add_many_test_resources(
            MessageCRUD,
            [{"content": "Another declaration"}],
            token_admin_read_write,
            parent_id=other_parent_id,
        )
        await self._add_public_read_policy(
            other_messages[0].id, add_one_test_access_policy
        )

        start = datetime(2026, 9, 1)
        async with await get_async_session() as session:
            await session.exec(
                delete(AccessLog).where(
                    col(AccessLog.resource_id).in_([message.id for message in messages])
                )
            )
            # The fourth paragraph represents an entity without timestamp logs.
            session.add_all(
                [
                    AccessLog(
                        resource_id=message.id,
                        action=Action.own,
                        status_code=201,
                        time=start + timedelta(days=index),
                    )
                    for index, message in enumerate(messages)
                    if index != 3
                ]
            )
            session.add_all(
                [
                    AccessLog(
                        resource_id=messages[index].id,
                        action=action,
                        status_code=status,
                        time=start + timedelta(days=day),
                    )
                    for index, action, status, day in [
                        (0, Action.write, 200, 3),
                        (0, Action.write, 200, 4),
                        (2, Action.write, 200, 4),
                        (1, Action.write, 403, 5),
                        (1, Action.read, 200, 6),
                    ]
                ]
            )
            await session.commit()

        params = [
            ("parent-id", str(parent_id)),
            ("sort", "last-modified-date"),
            ("direction", direction),
        ]
        if include_metadata:
            params.append(("include", "last-modified-date"))
        response = await self.async_client.get(
            f"{self.router_path}snapshot", params=params
        )

        assert response.status_code == 200, response.text
        assert response.headers["X-Entity-Cursor"].isdigit()
        # The fixture returns messages by ascending identifier, including the tie.
        expected = [messages[1], messages[0], messages[2], messages[3]]
        if direction == "desc":
            expected = [messages[0], messages[2], messages[1], messages[3]]
        items = response.json()
        assert [item["id"] for item in items] == [
            str(message.id) for message in expected
        ]
        if include_metadata:
            dates = {item["id"]: item["last_modified_date"] for item in items}
            assert dates[str(messages[1].id)] == (start + timedelta(days=1)).isoformat()
            assert dates[str(messages[0].id)] == dates[str(messages[2].id)]
            assert dates[str(messages[3].id)] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [linkedin_identity], indirect=True
    )
    async def test_linkedin_answer_lifecycle_and_ownership(
        self,
        mocked_provide_http_token_payload,
        add_one_test_access_policy,
    ):
        """LinkedIn owns an answer created below a publicly connectable question."""
        parent_id = uuid4()
        await add_one_test_access_policy(
            {
                "resource_id": str(parent_id),
                "action": "connect",
                "public": True,
            },
            model=Question,
        )

        created = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/message/", json=one_test_message
        )
        assert created.status_code == 201
        resource_id = created.json()["id"]

        current_user = await self.async_client.get("/api/v1/user/me")
        policies = await self.async_client.get(
            f"/api/v1/access/policy/resource/{resource_id}"
        )
        collection = await self.async_client.get(self.router_path)
        snapshot = await self.async_client.get(f"{self.router_path}snapshot")
        by_id = await self.async_client.get(f"{self.router_path}{resource_id}")
        assert current_user.status_code == 200
        assert policies.status_code == 200
        assert collection.status_code == 200
        assert snapshot.status_code == 200
        assert by_id.status_code == 200
        assert any(
            policy["action"] == "own"
            and policy["identity_id"] == current_user.json()["id"]
            for policy in policies.json()
        )

        updated = await self.async_client.put(
            f"{self.router_path}{resource_id}", json=message_update_data
        )
        deleted = await self.async_client.delete(f"{self.router_path}{resource_id}")
        assert updated.status_code == 200
        assert deleted.status_code == 200

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_parent_attached_creation_preserves_hierarchy_conflict(
        self, mocked_provide_http_token_payload, add_one_test_access_policy, monkeypatch
    ):
        parent_id = uuid4()
        await add_one_test_access_policy(
            {"resource_id": str(parent_id), "action": "connect", "public": True},
            model=Question,
        )
        cycle_check = AsyncMock(
            side_effect=HTTPException(
                status_code=409, detail="Hierarchy cycle detected."
            )
        )
        monkeypatch.setattr(ResourceHierarchyCRUD, "_check_cycle", cycle_check)

        response = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/message/",
            json={"content": "answer"},
        )

        cycle_check.assert_awaited_once()
        assert response.status_code == 409
        assert response.json() == {"detail": "Hierarchy cycle detected."}

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_confidential_stored_encrypted_and_read_plaintext(
        self, mocked_provide_http_token_payload, add_one_test_access_policy
    ):
        """The confidential field is an envelope at rest and plaintext over the API."""
        parent_id = uuid4()
        await add_one_test_access_policy(
            {"resource_id": str(parent_id), "action": "connect", "public": True},
            model=Question,
        )

        created = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/message/",
            json={"content": "public answer", "confidential": "top secret"},
        )
        assert created.status_code == 201
        resource_id = created.json()["id"]
        assert created.json()["confidential"] == "top secret"

        async with await get_async_session() as session:
            stored = await session.get(Message, UUID(resource_id))
            assert stored is not None
            stored_confidential = getattr(stored, "confidential")
            assert is_encryption_envelope(stored_confidential)
            assert "top secret" not in str(stored_confidential)

        by_id = await self.async_client.get(f"{self.router_path}{resource_id}")
        assert by_id.status_code == 200
        assert by_id.json()["confidential"] == "top secret"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_confidential_absent_stays_null(
        self, mocked_provide_http_token_payload, add_one_test_access_policy
    ):
        """A message without a confidential value stores SQL NULL and reads back None."""
        parent_id = uuid4()
        await add_one_test_access_policy(
            {"resource_id": str(parent_id), "action": "connect", "public": True},
            model=Question,
        )

        created = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/message/",
            json={"content": "answer without a secret"},
        )
        assert created.status_code == 201
        resource_id = created.json()["id"]
        assert created.json()["confidential"] is None

        async with await get_async_session() as session:
            stored = await session.get(Message, UUID(resource_id))
            assert stored is not None
            assert getattr(stored, "confidential") is None

        by_id = await self.async_client.get(f"{self.router_path}{resource_id}")
        assert by_id.status_code == 200
        assert by_id.json()["confidential"] is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_confidential_tampered_envelope_fails_closed(
        self, mocked_provide_http_token_payload, add_one_test_access_policy
    ):
        """A tampered stored envelope is rejected instead of returning plaintext."""
        parent_id = uuid4()
        await add_one_test_access_policy(
            {"resource_id": str(parent_id), "action": "connect", "public": True},
            model=Question,
        )

        created = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/message/",
            json={"content": "answer", "confidential": "classified"},
        )
        assert created.status_code == 201
        resource_id = created.json()["id"]

        async with await get_async_session() as session:
            stored = await session.get(Message, UUID(resource_id))
            assert stored is not None
            envelope = dict(getattr(stored, "confidential"))
            ciphertext = envelope["ciphertext"]
            envelope["ciphertext"] = (
                "A" if ciphertext[0] != "A" else "B"
            ) + ciphertext[1:]
            setattr(stored, "confidential", envelope)
            session.add(stored)
            await session.commit()

        response = await self.async_client.get(f"{self.router_path}{resource_id}")
        assert response.status_code == 404

    # POST tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_post_success(
        self, test_data_single, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST message success."""
        await super().run_post_success(
            test_data_single, mocked_provide_http_token_payload, access_to_one_parent
        )

    @pytest.mark.anyio
    async def test_post_missing_auth(self, test_data_single, access_to_one_parent):
        """Test POST fails without authentication."""
        await super().run_post_missing_auth(test_data_single, access_to_one_parent)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_admin_write, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_post_fails_authorization(
        self, test_data_single, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST message fails without proper authorization."""
        await super().run_post_fails_authorization(
            test_data_single, mocked_provide_http_token_payload, access_to_one_parent
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_post_invalid_data(
        self, test_data_wrong, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST message with invalid data fails."""
        await super().run_post_invalid_data(
            test_data_wrong, mocked_provide_http_token_payload, access_to_one_parent
        )

    # @pytest.mark.anyio
    # @pytest.mark.parametrize(
    #     "mocked_provide_http_token_payload",
    #     [token_admin_read_write, token_user1_read_write],
    #     indirect=True,
    # )
    # async def test_post_with_parent_success(
    #     self, test_data_single, access_to_one_parent, mocked_provide_http_token_payload
    # ):
    #     """Test POST message with parent question success."""
    #     await super().run_post_with_parent_success(
    #         test_data_single, access_to_one_parent, mocked_provide_http_token_payload
    #     )

    # GET tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_user1_read],
        indirect=True,
    )
    async def test_get_all_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all messages success."""
        await super().run_get_all_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    async def test_get_all_missing_auth(self, added_resources):
        """Test GET all fails without authentication."""
        await super().run_get_all_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin], indirect=True
    )
    async def test_get_all_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all fails without proper authorization."""
        await super().run_get_all_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_get_by_id_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET message by ID success."""
        await super().run_get_by_id_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_get_by_id_not_found(self, mocked_provide_http_token_payload):
        """Test GET by ID returns 404 for non-existent message."""
        await super().run_get_by_id_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_admin_write, token_user1_write],
        indirect=True,
    )
    async def test_get_by_id_with_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
        access_to_one_parent,
    ):
        """Test optional-auth GET message by ID succeeds with auth and public policy."""
        await super().run_get_by_id_with_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_user1_write], indirect=True
    )
    async def test_get_by_id_with_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource, access_to_one_parent
    ):
        """Test optional-auth GET message by ID returns 404 with auth and no public policy."""
        await super().run_get_by_id_with_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
        access_to_one_parent,
    ):
        """Test optional-auth GET message by ID succeeds without auth when public policy exists."""
        await super().run_get_by_id_without_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource, access_to_one_parent
    ):
        """Test optional-auth GET message by ID returns 404 without auth and no public policy."""
        await super().run_get_by_id_without_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
            access_to_one_parent,
        )

    # PUT tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_success(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT message success."""
        await super().run_put_success(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_not_found(self, update_data, mocked_provide_http_token_payload):
        """Test PUT returns 404 for non-existent message."""
        await super().run_put_not_found(update_data, mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_put_missing_auth(self, added_resources, update_data):
        """Test PUT fails without authentication."""
        await super().run_put_missing_auth(added_resources, update_data)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_put_fails_authorization(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT message fails without proper authorization."""
        await super().run_put_fails_authorization(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_fails_invalid_data(
        self, added_resources, test_data_wrong, mocked_provide_http_token_payload
    ):
        """Test PUT message with invalid data fails."""
        await super().run_put_fails_invalid_data(
            added_resources, test_data_wrong, mocked_provide_http_token_payload
        )

    # DELETE tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE message success."""
        await super().run_delete_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_not_found(self, mocked_provide_http_token_payload):
        """Test DELETE returns 404 for non-existent message."""
        await super().run_delete_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_delete_missing_auth(self, added_resources):
        """Test DELETE fails without authentication."""
        await super().run_delete_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_delete_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE message fails without proper authorization."""
        await super().run_delete_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )


# ============================================================================
# Numerical (Answer) Tests
# ============================================================================


class TestNumerical(BaseTest):
    """Test suite for Numerical CRUD endpoints."""

    crud = NumericalCRUD
    model = Numerical
    router_path = "/api/v1/quiz/numerical/"
    _test_data_single = one_test_numerical
    _test_data_wrong = wrong_test_numericals
    _test_data_many = many_test_numericals
    _test_data_update = numerical_update_data

    # Hierarchical routing (Numerical requires parent Question)
    _hierarchical_router_path = "/api/v1/quiz/question/{parent_id}/numerical/"
    _parent_model = Question

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [linkedin_identity], indirect=True
    )
    async def test_linkedin_numerical_lifecycle(
        self,
        mocked_provide_http_token_payload,
        add_one_test_access_policy,
    ):
        """LinkedIn can create, read, update, and delete a numerical answer."""
        parent_id = uuid4()
        await add_one_test_access_policy(
            {
                "resource_id": str(parent_id),
                "action": "connect",
                "public": True,
            },
            model=Question,
        )

        created = await self.async_client.post(
            f"/api/v1/quiz/question/{parent_id}/numerical/",
            json=one_test_numerical,
        )
        assert created.status_code == 201
        resource_id = created.json()["id"]
        assert (await self.async_client.get(self.router_path)).status_code == 200
        assert (
            await self.async_client.get(f"{self.router_path}snapshot")
        ).status_code == 200
        assert (
            await self.async_client.get(f"{self.router_path}{resource_id}")
        ).status_code == 200

        updated = await self.async_client.put(
            f"{self.router_path}{resource_id}", json=numerical_update_data
        )
        deleted = await self.async_client.delete(f"{self.router_path}{resource_id}")
        assert updated.status_code == 200
        assert deleted.status_code == 200

    # POST tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_post_success(
        self, test_data_single, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST numerical success."""
        await super().run_post_success(
            test_data_single, mocked_provide_http_token_payload, access_to_one_parent
        )

    @pytest.mark.anyio
    async def test_post_missing_auth(self, test_data_single, access_to_one_parent):
        """Test POST fails without authentication."""
        await super().run_post_missing_auth(test_data_single, access_to_one_parent)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_admin_write, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_post_fails_authorization(
        self, test_data_single, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST numerical fails without proper authorization."""
        await super().run_post_fails_authorization(
            test_data_single, mocked_provide_http_token_payload, access_to_one_parent
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_post_invalid_data(
        self, test_data_wrong, mocked_provide_http_token_payload, access_to_one_parent
    ):
        """Test POST numerical with invalid data fails."""
        await super().run_post_invalid_data(
            test_data_wrong, mocked_provide_http_token_payload, access_to_one_parent
        )

    # @pytest.mark.anyio
    # @pytest.mark.parametrize(
    #     "mocked_provide_http_token_payload",
    #     [token_admin_read_write, token_user1_read_write],
    #     indirect=True,
    # )
    # async def test_post_with_parent_success(
    #     self, test_data_single, access_to_one_parent, mocked_provide_http_token_payload
    # ):
    #     """Test POST numerical with parent question success."""
    #     await super().run_post_with_parent_success(
    #         test_data_single, access_to_one_parent, mocked_provide_http_token_payload
    #     )

    # GET tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read, token_user1_read],
        indirect=True,
    )
    async def test_get_all_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all numericals success."""
        await super().run_get_all_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    async def test_get_all_missing_auth(self, added_resources):
        """Test GET all fails without authentication."""
        await super().run_get_all_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin], indirect=True
    )
    async def test_get_all_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET all fails without proper authorization."""
        await super().run_get_all_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin_read_write, token_user1_read_write],
        indirect=True,
    )
    async def test_get_by_id_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test GET numerical by ID success."""
        await super().run_get_by_id_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_get_by_id_not_found(self, mocked_provide_http_token_payload):
        """Test GET by ID returns 404 for non-existent numerical."""
        await super().run_get_by_id_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_admin_write, token_user1_write],
        indirect=True,
    )
    async def test_get_by_id_with_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
        access_to_one_parent,
    ):
        """Test optional-auth GET numerical by ID succeeds with auth and public policy."""
        await super().run_get_by_id_with_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_user1_write], indirect=True
    )
    async def test_get_by_id_with_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource, access_to_one_parent
    ):
        """Test optional-auth GET numerical by ID returns 404 with auth and no public policy."""
        await super().run_get_by_id_with_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_public_policy_success(
        self,
        register_current_user,
        add_one_test_resource,
        add_one_test_access_policy,
        access_to_one_parent,
    ):
        """Test optional-auth GET numerical by ID succeeds without auth when public policy exists."""
        await super().run_get_by_id_without_auth_and_public_policy_success(
            register_current_user,
            add_one_test_resource,
            add_one_test_access_policy,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_get_by_id_without_auth_and_without_public_policy_fails(
        self, register_current_user, add_one_test_resource, access_to_one_parent
    ):
        """Test optional-auth GET numerical by ID returns 404 without auth and no public policy."""
        await super().run_get_by_id_without_auth_and_without_public_policy_fails(
            register_current_user,
            add_one_test_resource,
            access_to_one_parent,
        )

    # PUT tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_success(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT numerical success."""
        await super().run_put_success(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_not_found(self, update_data, mocked_provide_http_token_payload):
        """Test PUT returns 404 for non-existent numerical."""
        await super().run_put_not_found(update_data, mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_put_missing_auth(self, added_resources, update_data):
        """Test PUT fails without authentication."""
        await super().run_put_missing_auth(added_resources, update_data)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_put_fails_authorization(
        self, added_resources, update_data, mocked_provide_http_token_payload
    ):
        """Test PUT numerical fails without proper authorization."""
        await super().run_put_fails_authorization(
            added_resources, update_data, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_put_fails_invalid_data(
        self, added_resources, test_data_wrong, mocked_provide_http_token_payload
    ):
        """Test PUT numerical with invalid data fails."""
        await super().run_put_fails_invalid_data(
            added_resources, test_data_wrong, mocked_provide_http_token_payload
        )

    # DELETE tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_success(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE numerical success."""
        await super().run_delete_success(
            added_resources, mocked_provide_http_token_payload
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload", [token_admin_read_write], indirect=True
    )
    async def test_delete_not_found(self, mocked_provide_http_token_payload):
        """Test DELETE returns 404 for non-existent numerical."""
        await super().run_delete_not_found(mocked_provide_http_token_payload)

    @pytest.mark.anyio
    async def test_delete_missing_auth(self, added_resources):
        """Test DELETE fails without authentication."""
        await super().run_delete_missing_auth(added_resources)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "mocked_provide_http_token_payload",
        [token_admin, token_user1_read, token_user1_write],
        indirect=True,
    )
    async def test_delete_fails_authorization(
        self, added_resources, mocked_provide_http_token_payload
    ):
        """Test DELETE numerical fails without proper authorization."""
        await super().run_delete_fails_authorization(
            added_resources, mocked_provide_http_token_payload
        )


# ============================================================================
# COMMENTED OUT: Parent-Child Relationship Tests
# ============================================================================
# TODO: Implement these once basic CRUD tests pass
# These will be moved to BaseTest to make them reusable
#
# ============================================================================
# 1. Tests for POST with parent_id (Message and Numerical)
# ============================================================================
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_post_with_parent_id_success(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     add_one_test_resource,
#     mocked_provide_http_token_payload,
# ):
#     """Test successful POST of a message/numerical with parent question."""
#     app_override_provide_http_token_payload
#
#     # Create a parent question first
#     parent_question = await add_one_test_resource(
#         QuestionCRUD, one_test_question, mocked_provide_http_token_payload
#     )
#
#     # Create child with parent_id
#     child_data = {**self._test_data_single, "questions": [str(parent_question.id)]}
#     response = await async_client.post(self.router_path, json=child_data)
#
#     assert response.status_code == 201
#     content = response.json()
#     # Verify the relationship was created
#     assert len(content["questions"]) == 1
#     assert content["questions"][0]["id"] == str(parent_question.id)
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_post_without_parent_id_fails(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     mocked_provide_http_token_payload,
# ):
#     """Test POST without parent_id fails (for resources requiring parent)."""
#     app_override_provide_http_token_payload
#
#     # Try to create child without parent_id
#     response = await async_client.post(self.router_path, json=self._test_data_single)
#
#     # Should fail because resource is not allow_standalone
#     assert response.status_code == 403
#     content = response.json()
#     assert "Forbidden" in content["detail"]
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_post_with_nonexistent_parent_id_fails(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     mocked_provide_http_token_payload,
# ):
#     """Test POST with non-existent parent_id fails."""
#     app_override_provide_http_token_payload
#
#     # Create child with non-existent parent_id
#     fake_parent_id = str(uuid.uuid4())
#     child_data = {**self._test_data_single, "questions": [fake_parent_id]}
#     response = await async_client.post(self.router_path, json=child_data)
#
#     # Should fail because parent doesn't exist
#     assert response.status_code == 403
#     content = response.json()
#     assert "Forbidden" in content["detail"]
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_post_with_multiple_parents_success(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     add_many_test_resources,
#     mocked_provide_http_token_payload,
# ):
#     """Test POST child linked to multiple parents."""
#     app_override_provide_http_token_payload
#
#     # Create multiple parent questions
#     parent_questions = await add_many_test_resources(
#         QuestionCRUD,
#         many_test_questions[:2],
#         mocked_provide_http_token_payload,
#     )
#
#     # Create child linked to both parents
#     child_data = {
#         **self._test_data_single,
#         "questions": [str(q.id) for q in parent_questions],
#     }
#     response = await async_client.post(self.router_path, json=child_data)
#
#     assert response.status_code == 201
#     content = response.json()
#     assert len(content["questions"]) == 2
#     question_ids = [q["id"] for q in content["questions"]]
#     assert str(parent_questions[0].id) in question_ids
#     assert str(parent_questions[1].id) in question_ids
#
# ============================================================================
# 2. Tests for GET parent with children (Question with Message/Numerical)
# ============================================================================
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_get_parent_with_children(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     add_one_test_resource,
#     mocked_provide_http_token_payload,
# ):
#     """Test GET parent by ID includes children."""
#     app_override_provide_http_token_payload
#
#     # Create a parent (e.g., question)
#     parent = await add_one_test_resource(
#         QuestionCRUD, one_test_question, mocked_provide_http_token_payload
#     )
#
#     # Create multiple children for this parent
#     for child_data in many_test_messages[:2]:  # or many_test_numericals
#         child_with_parent = {**child_data, "questions": [str(parent.id)]}
#         await async_client.post("/api/v1/quiz/message/", json=child_with_parent)
#
#     # GET the parent and verify children are included
#     response = await async_client.get(f"/api/v1/quiz/question/{parent.id}")
#
#     assert response.status_code == 200
#     content = response.json()
#     assert content["id"] == str(parent.id)
#     assert "messages" in content  # or "numericals"
#     assert len(content["messages"]) == 2
#
# @pytest.mark.anyio
# @pytest.mark.parametrize(
#     "mocked_provide_http_token_payload",
#     [token_admin_read_write],
#     indirect=True,
# )
# async def test_get_parent_with_multiple_child_types(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     add_one_test_resource,
#     mocked_provide_http_token_payload,
# ):
#     """Test GET parent includes both child types (Message + Numerical)."""
#     app_override_provide_http_token_payload
#
#     # Create a question
#     question = await add_one_test_resource(
#         QuestionCRUD, one_test_question, mocked_provide_http_token_payload
#     )
#
#     # Create a message child
#     message_with_parent = {**one_test_message, "questions": [str(question.id)]}
#     await async_client.post("/api/v1/quiz/message/", json=message_with_parent)
#
#     # Create a numerical child
#     numerical_with_parent = {**one_test_numerical, "questions": [str(question.id)]}
#     await async_client.post("/api/v1/quiz/numerical/", json=numerical_with_parent)
#
#     # GET the question and verify both children are included
#     response = await async_client.get(f"/api/v1/quiz/question/{question.id}")
#
#     assert response.status_code == 200
#     content = response.json()
#     assert "messages" in content
#     assert "numericals" in content
#     assert len(content["messages"]) == 1
#     assert len(content["numericals"]) == 1
#
# @pytest.mark.anyio
# async def test_get_public_parent_with_children(
#     self,
#     async_client,
#     app_override_provide_http_token_payload,
#     add_one_test_resource,
#     add_test_policy_for_resource,
# ):
#     """Test GET public parent includes children without authentication."""
#     app_override_provide_http_token_payload
#
#     # Create a public parent
#     parent = await add_one_test_resource(
#         QuestionCRUD, one_test_question, token_admin_read_write
#     )
#
#     # Make it public
#     policy = {
#         "resource_id": parent.id,
#         "action": "read",
#         "public": True,
#     }
#     await add_test_policy_for_resource(policy)
#
#     # Create a child for this parent
#     child_with_parent = {**one_test_message, "questions": [str(parent.id)]}
#     await async_client.post("/api/v1/quiz/message/", json=child_with_parent)
#
#     # GET the public parent endpoint
#     response = await async_client.get(f"/api/v1/quiz/question/{parent.id}")
#
#     assert response.status_code == 200
#     content = response.json()
#     assert "messages" in content
#     assert len(content["messages"]) == 1
#
# ============================================================================
# How to make these generic in BaseTest:
# ============================================================================
#
# In BaseTest, add class attributes:
#   - _parent_crud: Optional[Type[BaseCRUD]] = None
#   - _parent_test_data: Optional[dict] = None
#   - _parent_relationship_field: Optional[str] = None  # e.g., "questions"
#   - _child_relationship_field: Optional[str] = None  # e.g., "messages" or "numericals"
#
# Then test classes would set:
#   class TestMessageEndpoints(BaseTest):
#       _parent_crud = QuestionCRUD
#       _parent_test_data = one_test_question
#       _parent_relationship_field = "questions"
#
#   class TestQuestionEndpoints(BaseTest):
#       _child_cruds = [MessageCRUD, NumericalCRUD]
#       _child_test_data = [one_test_message, one_test_numerical]
#       _child_relationship_fields = ["messages", "numericals"]
#
# BaseTest would check these attributes and skip parent/child tests if None.
# ============================================================================
