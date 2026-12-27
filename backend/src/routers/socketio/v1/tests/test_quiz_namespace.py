"""Tests for Quiz SocketIO namespaces (Message, Question, Numerical)."""

from datetime import datetime
from uuid import UUID, uuid4

import pytest

from crud.access import AccessPolicyCRUD
from crud.quiz import MessageCRUD, NumericalCRUD, QuestionCRUD
from models.access import Action
from models.quiz import Message, Numerical, Question
from tests.utils import (
    session_id_admin_read_write_socketio,
    session_id_linkedin_socketio,
    session_id_user1_read_write_socketio,
    session_id_user2_read_write_socketio,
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
)

from .base import BaseSocketIOTest


class TestQuestion(BaseSocketIOTest):
    """Test suite for Question SocketIO namespace."""

    namespace_path = "/question"
    crud = QuestionCRUD
    model = Question
    _test_data_single = one_test_question
    _test_data_many = many_test_questions
    _test_data_update = question_update_data
    _parent_model = None  # Question is standalone

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids", [[session_id_linkedin_socketio]], indirect=True
    )
    async def test_linkedin_connects_but_cannot_create_question(
        self, socketio_test_client, session_ids
    ):
        """LinkedIn can join the read channel but question creation stays Microsoft-only."""
        connection = await socketio_test_client(
            client_config=self.client_config(), session_id=session_ids[0]
        )
        await connection.connect()
        await connection.client.emit(
            "submit",
            {"payload": {**self._test_data_single}},
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        assert {
            "error": "access",
            "code": "authorization-failed",
        } in connection.responses("status", self.namespace_path)
        await connection.client.disconnect()

    # Submit Create Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_submit_create_with_parent_success(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful message creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            session_ids,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_with_parent_fails(
        self,
        socketio_test_client,
        access_to_one_parent,
    ):
        """Test failing question creation."""
        await super().run_submit_create_fails(
            socketio_test_client,
            access_to_one_parent=access_to_one_parent,
            expected_error="No session id.",
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    @pytest.mark.anyio
    async def test_submit_create_without_parent_success(
        self,
        socketio_test_client,
        session_ids,
    ):
        """Test successful question creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            session_ids,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_fails(
        self,
        socketio_test_client,
    ):
        """Test failing question creation."""
        await super().run_submit_create_fails(
            socketio_test_client,
            expected_error="No session id.",
        )

    # Submit Update Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_submit_update_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful question update."""
        await super().run_submit_update_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Delete Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_delete_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful question deletion."""
        await super().run_delete_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Share Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_share_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        add_one_test_group,
        register_one_identity,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful question sharing."""
        await super().run_share_success(
            socketio_test_client,
            add_one_test_resource,
            add_one_test_group,
            register_one_identity,
            session_ids,
            access_to_one_parent,
        )

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_read_and_get_children(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
        add_one_test_resource,
    ):
        """Test that read returns children of a question."""

        connection = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        await connection.connect(
            query_parameters={
                "request-access-data": True,
            }
        )
        await connection.client.sleep(0.2)
        current_user = await connection.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user,
        )

        # Create one message under the question
        messages = []
        for message_data in many_test_messages:
            message = await add_one_test_resource(
                MessageCRUD,
                message_data,
                current_user,
                parent_id=question.id,
            )
            messages.append(message)

        # Read the question
        await connection.client.emit(
            "read",
            str(question.id),
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        # Check transferred events
        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == str(question.id)
        assert (
            "hierarchies" in transfer_data[0]
        ), "Expected inherit flag in transferred data"
        children = transfer_data[0]["hierarchies"]
        assert len(children) == 3, "Expected one child in transferred data"
        for children_data, message, idx in zip(
            children, messages, range(len(messages))
        ):
            assert (
                UUID(children_data["child_id"]) == message.id
            ), "Expected parent_id to match"
            assert (
                "inherit" in children_data
            ), "Expected inherit flag in transferred data"
            assert not children_data[
                "inherit"
            ], "Expected default inherit flag to be False"
            assert (
                children_data["order"] == idx + 1
            ), "Expected default order to match index of creation"

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_link_a_message_to_question(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
        add_one_test_resource,
    ):
        """Test that read returns children of a question."""

        connection = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        await connection.connect(
            query_parameters={
                "request-access-data": True,
            }
        )
        await connection.client.sleep(0.2)
        current_user = await connection.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user,
        )

        # Create one message
        message = one_test_message.copy()
        created_message = await add_one_test_resource(
            MessageCRUD,
            message,
            current_user,
        )

        # Read the question
        await connection.client.emit(
            "link",
            {"parent_id": str(question.id), "child_id": str(created_message.id)},
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        # Check transferred events
        status_data = connection.responses("status", self.namespace_path)

        # The child's rooms receive the status in the child's namespace (/message);
        # this /question connection receives it once through the parent namespace.
        assert len(status_data) == 1
        assert status_data[0]["id"] == str(created_message.id)
        assert status_data[0]["parent_id"] == str(question.id)
        assert status_data[0]["inherit"] is False
        assert status_data[0]["order"] == 1


class TestMessage(BaseSocketIOTest):
    """Test suite for Message SocketIO namespace."""

    namespace_path = "/message"
    crud = MessageCRUD
    model = Message
    _test_data_single = one_test_message
    _test_data_many = many_test_messages
    _test_data_update = message_update_data
    _parent_model = Question

    @pytest.mark.anyio
    async def test_confidential_updates_broadcast_fresh_dates_to_all_subscribers(
        self, socketio_test_client
    ):
        """Selecting and releasing a paragraph refreshes sorting metadata for every reader."""
        writer = await socketio_test_client(client_config=self.client_config())
        reader = await socketio_test_client(client_config=self.client_config())
        try:
            for connection in (writer, reader):
                await connection.connect(
                    query_parameters={
                        "request-access-data": "true",
                        "data-on-connect": "false",
                    }
                )
            await writer.client.emit(
                "submit",
                {
                    "payload": {"content": "Declaration paragraph", "confidential": ""},
                    "access_policies": [{"public": True, "action": "write"}],
                },
                namespace=self.namespace_path,
            )
            await writer.client.sleep(0.5)
            resource_id = next(
                status["id"]
                for status in writer.responses("status", self.namespace_path)
                if status.get("success") == "created"
            )
            for connection in (writer, reader):
                await connection.client.emit(
                    "read", resource_id, namespace=self.namespace_path
                )
            await reader.client.sleep(0.5)
            initial = reader.responses("transferred", self.namespace_path)[-1]
            creation_date = initial["creation_date"]
            previous_modified_date = initial["last_modified_date"]

            for confidential in ("Alex", ""):
                counts = [
                    len(connection.responses("transferred", self.namespace_path))
                    for connection in (writer, reader)
                ]
                await writer.client.emit(
                    "submit",
                    {"payload": {"id": resource_id, "confidential": confidential}},
                    namespace=self.namespace_path,
                )
                await reader.client.sleep(0.5)
                async with MessageCRUD() as crud:
                    metadata = await crud.logging_crud.read_entity_metadata(
                        [UUID(resource_id)]
                    )
                modified_date = metadata[UUID(resource_id)]["last_modified_date"]
                assert modified_date is not None
                for connection, count in zip((writer, reader), counts):
                    transfers = connection.responses("transferred", self.namespace_path)
                    assert len(transfers) == count + 1
                    updated = transfers[-1]
                    assert updated["confidential"] == confidential
                    assert updated["creation_date"] == creation_date
                    assert updated["last_modified_date"] == modified_date.isoformat()
                    assert datetime.fromisoformat(
                        updated["last_modified_date"]
                    ) > datetime.fromisoformat(previous_modified_date)
                previous_modified_date = modified_date.isoformat()
        finally:
            await writer.client.disconnect()
            await reader.client.disconnect()

    @pytest.mark.anyio
    @pytest.mark.parametrize("public_action", [Action.write, Action.read])
    async def test_anonymous_submit_update_requires_public_write(
        self, socketio_test_client, public_action
    ):
        connection = await socketio_test_client(client_config=self.client_config())
        await connection.connect()
        await connection.client.emit(
            "submit",
            {
                "payload": {**one_test_message},
                "access_policies": [{"public": True, "action": public_action.value}],
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)
        created = next(
            status
            for status in connection.responses("status", self.namespace_path)
            if status.get("success") == "created"
        )
        resource_id = UUID(created["id"])
        await connection.client.emit(
            "submit",
            {"payload": {"id": str(resource_id), **message_update_data}},
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        statuses = connection.responses("status", self.namespace_path)
        updated_status = {"success": "updated", "id": str(resource_id)}
        if public_action == Action.write:
            assert updated_status in statuses
            transferred = connection.responses("transferred", self.namespace_path)[-1]
            assert transferred["id"] == str(resource_id)
            for key, value in message_update_data.items():
                assert transferred[key] == value
        else:
            assert updated_status not in statuses
            assert any(status.get("error") for status in statuses)

        async with MessageCRUD() as crud:
            stored = await crud.read_by_id(resource_id)
            expected = (
                message_update_data
                if public_action == Action.write
                else one_test_message
            )
            for key, value in expected.items():
                assert getattr(stored, key) == value
            logs = await crud.logging_crud.read(
                resource_id=resource_id,
                action=Action.write,
                required_action=Action.read,
            )
            if public_action == Action.write:
                assert len(logs) == 1
                assert logs[0].identity_id is None
                assert logs[0].status_code == 200
            else:
                assert logs == []
        await connection.client.disconnect()

    # Submit Create Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_submit_create_with_parent_success(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful message creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            session_ids,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_with_parent_success(
        self,
        socketio_test_client,
        access_to_one_parent,
    ):
        """Test successful question creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            access_to_one_parent=access_to_one_parent,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    @pytest.mark.anyio
    async def test_submit_create_without_parent_success(
        self,
        socketio_test_client,
    ):
        """Test successful question creation."""
        await super().run_submit_create_success(
            socketio_test_client,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_success(
        self,
        socketio_test_client,
    ):
        """Test successful question creation."""
        await super().run_submit_create_success(
            socketio_test_client,
        )

    # TBD: move those general functionality tests to protected_resource tests
    # once implemented for all resource types, and just keep quiz-specific tests here.
    # Read tests:
    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_and_read_returns_read_access_right(
        self,
        socketio_test_client,
    ):
        """Test that an anonymous read of one public message includes read access."""

        connection = await socketio_test_client(client_config=self.client_config())

        await connection.connect(query_parameters={"request-access-data": "true"})
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [{"public": True, "action": "read"}],
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)
        created_status = next(
            status for status in status_data if status.get("success") == "created"
        )
        created_id = created_status["id"]

        await connection.client.emit(
            "read",
            created_id,
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == created_id
        assert transfer_data[0]["access_right"] == "read"

    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_and_write_returns_write_access_right(
        self,
        socketio_test_client,
    ):
        """Test that an anonymous read of one public message includes write access."""

        connection = await socketio_test_client(client_config=self.client_config())

        await connection.connect(query_parameters={"request-access-data": "true"})
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [{"public": True, "action": "write"}],
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)
        created_status = next(
            status for status in status_data if status.get("success") == "created"
        )
        created_id = created_status["id"]

        await connection.client.emit(
            "read",
            created_id,
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == created_id
        assert transfer_data[0]["access_right"] == "write"

    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_and_read_returns_connect_access_right(
        self,
        socketio_test_client,
    ):
        """Test that an anonymous read of one public message includes connect access."""

        connection = await socketio_test_client(client_config=self.client_config())

        await connection.connect(query_parameters={"request-access-data": "true"})
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [{"public": True, "action": "connect"}],
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)
        created_status = next(
            status for status in status_data if status.get("success") == "created"
        )
        created_id = created_status["id"]

        await connection.client.emit(
            "read",
            created_id,
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == created_id
        assert transfer_data[0]["access_right"] == "connect"

    # Only one public access policy can be attached to a resource at a time.
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_submit_create_public_with_duplicate_public_access_policies_fails(
        self,
        socketio_test_client,
    ):
        """Test that creating a public resource with duplicate public access policies fails."""

        connection = await socketio_test_client(client_config=self.client_config())

        await connection.connect(query_parameters={"request-access-data": "true"})
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [
                    {"public": True, "action": "connect"},
                    {"public": True, "action": "read"},
                ],
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)

        assert len(status_data) == 1
        assert (
            status_data[0]["detail"] == "409: Only one public access policy is allowed."
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_admin_read_write_socketio,
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
                session_id_admin_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_submit_create_with_multiple_access_policies(
        self,
        socketio_test_client,
        session_ids,
    ):
        """Test that creating a public resource with multiple access policies succeeds."""

        connection_submitter = await socketio_test_client(
            client_config=self.client_config()
        )
        connection_user1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        connection_user2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[2],
        )

        await connection_submitter.connect(
            query_parameters={"request-access-data": "true"}
        )
        await connection_user1.connect()
        await connection_user2.connect()
        current_user = await connection_submitter.current_user()
        current_user1 = await connection_user1.current_user()
        current_user2 = await connection_user2.current_user()
        await connection_submitter.client.sleep(0.2)

        await connection_submitter.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [
                    {"identity_id": str(current_user1.user_id), "action": "connect"},
                    {"identity_id": str(current_user2.user_id), "action": "read"},
                ],
            },
            namespace=self.namespace_path,
        )
        await connection_submitter.client.sleep(0.5)

        status_data = connection_submitter.responses("status", self.namespace_path)

        assert len(status_data) == 2
        assert status_data[0]["success"] == "created"
        resource_id = status_data[0]["id"]
        assert status_data[1]["success"] == "shared"
        assert status_data[1]["id"] == resource_id

        async with AccessPolicyCRUD() as access_crud:
            policies = await access_crud.read_access_policies_by_resource_id(
                current_user=current_user, resource_id=status_data[0]["id"]
            )
            assert len(policies) == 3
            assert any(
                policy.identity_id == current_user.user_id
                and policy.action == Action.own
                for policy in policies
            )
            assert any(
                policy.identity_id == current_user1.user_id
                and policy.action == Action.connect
                for policy in policies
            )
            assert any(
                policy.identity_id == current_user2.user_id
                and policy.action == Action.read
                for policy in policies
            )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_admin_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_submit_create_public_emits_shared(
        self,
        socketio_test_client,
        session_ids,
    ):
        """Test that creating a public resource with multiple access policies succeeds."""

        connection_submitter = await socketio_test_client(
            client_config=self.client_config()
        )
        connection_user1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        connection_user2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[2],
        )

        parent_id = uuid4()

        await connection_submitter.connect(
            query_parameters={"request-access-data": "true"}
        )
        await connection_user1.connect()
        await connection_user2.connect(query_parameters={"parent_id": str(parent_id)})
        await connection_submitter.client.sleep(0.2)

        await connection_submitter.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "access_policies": [{"public": True, "action": "read"}],
            },
            namespace=self.namespace_path,
        )
        await connection_submitter.client.sleep(0.5)

        status_data_submitter = connection_submitter.responses(
            "status", self.namespace_path
        )
        status_data_receiver1 = connection_user1.responses(
            "status", self.namespace_path
        )
        status_data_receiver2 = connection_user2.responses(
            "status", self.namespace_path
        )

        assert len(status_data_submitter) == 2
        assert status_data_submitter[0]["success"] == "created"
        resource_id = status_data_submitter[0]["id"]
        assert status_data_submitter[1]["success"] == "shared"
        assert status_data_submitter[1]["id"] == resource_id

        assert len(status_data_receiver1) == 1
        assert status_data_receiver1[0]["success"] == "shared"
        assert status_data_receiver1[0]["id"] == resource_id

        assert len(status_data_receiver2) == 1
        assert status_data_receiver2[0]["success"] == "shared"
        assert status_data_receiver2[0]["id"] == resource_id

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
                session_id_admin_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_submit_create_public_with_parent_announces_shared_to_unscoped_connections(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
        add_one_test_access_policy,
    ):
        """Test that a public create with a parent also reaches connections without a parent-id."""

        connection_submitter = await socketio_test_client(
            client_config=self.client_config()
        )
        connection_user1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        connection_user2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[2],
        )

        parent_id = await access_to_one_parent(
            Question, connection_submitter.token_payload()
        )
        current_user1 = await connection_user1.current_user()
        current_admin = await connection_user2.current_user()
        await add_one_test_access_policy(
            {
                "resource_id": str(parent_id),
                "identity_id": current_user1.user_id,
                "action": Action.read,
            },
            current_admin,
            Question,
        )

        await connection_submitter.connect(
            query_parameters={
                "request-access-data": "true",
                # "parent_id": str(parent_id),
            }
        )
        await connection_user1.connect(query_parameters={"parent-id": str(parent_id)})
        await connection_user2.connect()
        await connection_submitter.client.sleep(0.2)

        await connection_submitter.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "parent_id": str(parent_id),
                "access_policies": [{"public": True, "action": "read"}],
            },
            namespace=self.namespace_path,
        )
        await connection_submitter.client.sleep(0.5)

        status_data_submitter = connection_submitter.responses(
            "status", self.namespace_path
        )
        status_data_receiver1 = connection_user1.responses(
            "status", self.namespace_path
        )
        status_data_receiver2 = connection_user2.responses(
            "status", self.namespace_path
        )

        assert len(status_data_submitter) == 3
        assert status_data_submitter[0]["success"] == "created"
        resource_id = status_data_submitter[0]["id"]
        assert status_data_submitter[1]["success"] == "linked"
        assert status_data_submitter[1]["id"] == resource_id
        assert status_data_submitter[1]["parent_id"] == str(parent_id)
        assert status_data_submitter[1]["inherit"] is False
        assert status_data_submitter[1]["order"] == 1
        assert status_data_submitter[2]["success"] == "shared"
        assert status_data_submitter[2]["id"] == resource_id

        # Parent-scoped connections learn about the new child through `linked` only.
        assert len(status_data_receiver1) == 1
        assert status_data_receiver1[0]["success"] == "linked"
        assert status_data_receiver1[0]["id"] == resource_id
        assert status_data_receiver1[0]["inherit"] is False

        # Connections without a parent-id receive all public creates.
        assert len(status_data_receiver2) == 1
        assert status_data_receiver2[0]["success"] == "shared"
        assert status_data_receiver2[0]["id"] == resource_id

    # TBD: add tests for hierarchy creation on submit fro create.

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_submit_with_parent_and_read_returns_default_inherit_flag_false(
        self,
        socketio_test_client,
        access_to_one_parent,
    ):
        """Test that a submitted hierarchy includes the default inherit flag set to False on read with request-access-data."""

        connection = await socketio_test_client(client_config=self.client_config())

        parent_id = await access_to_one_parent(
            self._parent_model, connection.token_payload()
        )

        await connection.connect(
            query_parameters={
                "request-access-data": "true",
                "parent-id": str(parent_id),
            }
        )
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "parent_id": str(parent_id),
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)
        created_status = next(
            status for status in status_data if status.get("success") == "created"
        )
        created_id = created_status["id"]

        await connection.client.emit(
            "read",
            created_id,
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == created_id
        assert (
            "hierarchies" in transfer_data[0]
        ), "Expected inherit flag in transferred data"
        assert (
            "hierarchies" in transfer_data[0]
        ), "Expected inherit flag in transferred data"
        parent = transfer_data[0]["hierarchies"][0]
        assert UUID(parent["parent_id"]) == parent_id, "Expected parent_id to match"
        assert "inherit" in parent, "Expected inherit flag in transferred data"
        assert not parent["inherit"], "Expected default inherit flag to be False"
        assert parent["order"] == 1, "Expected default order to be 1"

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_submit_with_parent_and_read_returns_inherit_flag_true(
        self,
        socketio_test_client,
        access_to_one_parent,
    ):
        """Test that a submitted hierarchy includes the inherit flag set to True on read with request-access-data."""

        connection = await socketio_test_client(client_config=self.client_config())

        parent_id = await access_to_one_parent(
            self._parent_model, connection.token_payload()
        )

        await connection.connect(
            query_parameters={
                "request-access-data": "true",
                "parent-id": str(parent_id),
            }
        )
        await connection.client.sleep(0.2)

        await connection.client.emit(
            "submit",
            {
                "payload": {**self._test_data_single},
                "parent_id": str(parent_id),
                "inherit": True,
            },
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        status_data = connection.responses("status", self.namespace_path)
        created_status = next(
            status for status in status_data if status.get("success") == "created"
        )
        created_id = created_status["id"]

        await connection.client.emit(
            "read",
            created_id,
            namespace=self.namespace_path,
        )
        await connection.client.sleep(0.5)

        transfer_data = connection.responses("transferred", self.namespace_path)

        assert len(transfer_data) == 1
        assert transfer_data[0]["id"] == created_id
        assert (
            "hierarchies" in transfer_data[0]
        ), "Expected inherit flag in transferred data"
        assert (
            "hierarchies" in transfer_data[0]
        ), "Expected inherit flag in transferred data"
        parent = transfer_data[0]["hierarchies"][0]
        assert UUID(parent["parent_id"]) == parent_id, "Expected parent_id to match"
        assert "inherit" in parent, "Expected inherit flag in transferred data"
        assert parent["inherit"], "Expected default inherit flag to be False"
        assert parent["order"] == 1, "Expected default order to be 1"

    # Submit Update Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_submit_update_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful message update."""
        await super().run_submit_update_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Delete Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_delete_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful message deletion."""
        await super().run_delete_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Share Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_share_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        add_one_test_group,
        register_one_identity,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful message sharing."""
        await super().run_share_success(
            socketio_test_client,
            add_one_test_resource,
            add_one_test_group,
            register_one_identity,
            session_ids,
            access_to_one_parent,
        )

    # Connection with parent_id filter test
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
        ],
        indirect=True,
    )
    async def test_connect_with_parent_id_filter(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
        add_one_test_resource,
    ):
        """Test that connecting with parent-id only returns children of that parent."""

        connection = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        current_user = await connection.current_user()

        # Create two parent questions
        parent1_id = await access_to_one_parent(Question, connection.token_payload())
        parent2_id = await access_to_one_parent(Question, connection.token_payload())

        # Create one message under parent1
        message1 = await add_one_test_resource(
            MessageCRUD,
            one_test_message,
            current_user,
            parent_id=parent1_id,
        )

        # Create one message under parent2
        message2_data = {**one_test_message, "content": "Message for parent 2"}
        message2 = await add_one_test_resource(
            MessageCRUD,
            message2_data,
            current_user,
            parent_id=parent2_id,
        )

        # Connect with parent_id filter for parent1
        query_params = {"parent-id": str(parent1_id)}
        await connection.connect(query_parameters=query_params)
        await connection.client.sleep(0.3)

        # Check transferred events
        transferred_data = connection.responses("transferred", self.namespace_path)

        # Should only receive message1, not message2
        assert (
            len(transferred_data) == 1
        ), f"Expected 1 message for parent1, got {len(transferred_data)}"

        # Verify it's message1
        assert transferred_data[0]["id"] == str(message1.id)
        assert transferred_data[0]["content"] == one_test_message["content"]

        # Verify message2 was NOT received
        received_ids = [msg["id"] for msg in transferred_data]
        assert (
            str(message2.id) not in received_ids
        ), "Message2 should not be received when filtering for parent1"

        await connection.client.disconnect()

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_emit_message_to_question_and_other_user_in_message_namespace_and_common_parent_id_room_gets_status_linked(
        self,
        socketio_test_client,
        session_ids,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test that read returns children of a question."""

        connection1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        connection2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        current_user1 = await connection1.current_user()
        current_user2 = await connection2.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user1,
        )

        # User 1 shares the question with user 2 with read access.
        await add_one_test_access_policy(
            {
                "resource_id": str(question.id),
                "identity_id": current_user2.user_id,
                "action": Action.read,
            },
            current_user1,
            Question,
        )

        await connection1.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection2.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection1.client.sleep(0.2)

        # Create one message
        message = one_test_message.copy()
        await connection1.client.emit(
            "submit",
            {"payload": {**message}, "parent_id": str(question.id), "inherit": True},
            namespace=self.namespace_path,
        )
        await connection1.client.sleep(0.5)

        # Check transferred events
        status_data1 = connection1.responses("status", self.namespace_path)
        status_data2 = connection2.responses("status", self.namespace_path)

        # It's emitted twice: once in the self.namespace and in the parent namespace,
        # both with the same data, so we can just check one of them and the length.
        assert len(status_data1) == 3
        assert status_data1[0]["success"] == "created"
        created_message_id = status_data1[0]["id"]
        assert UUID(created_message_id)
        assert status_data1[1]["success"] == "linked"
        assert status_data1[1]["id"] == str(created_message_id)
        assert status_data1[1]["parent_id"] == str(question.id)
        assert status_data1[1]["inherit"]
        assert status_data1[1]["order"] == 1
        assert status_data1[2]["success"] == "shared"
        assert status_data1[2]["id"] == str(created_message_id)

        assert len(status_data2) == 1
        assert status_data2[0]["success"] == "linked"
        assert status_data2[0]["parent_id"] == str(question.id)
        assert status_data2[0]["inherit"]
        assert status_data2[0]["order"] == 1

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_emit_message_without_inherit_to_question_and_other_user_in_message_namespace_and_common_parent_id_room_gets_status_linked(
        self,
        socketio_test_client,
        session_ids,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test that read returns children of a question."""

        connection1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        connection2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        current_user1 = await connection1.current_user()
        current_user2 = await connection2.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user1,
        )

        # User 1 shares the question with user 2 with read access.
        await add_one_test_access_policy(
            {
                "resource_id": str(question.id),
                "identity_id": current_user2.user_id,
                "action": Action.read,
            },
            current_user1,
            Question,
        )

        await connection1.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection2.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection1.client.sleep(0.2)

        # Create one message
        message = one_test_message.copy()
        await connection1.client.emit(
            "submit",
            {"payload": {**message}, "parent_id": str(question.id), "inherit": False},
            namespace=self.namespace_path,
        )
        await connection1.client.sleep(0.5)

        # Check transferred events
        status_data1 = connection1.responses("status", self.namespace_path)
        status_data2 = connection2.responses("status", self.namespace_path)

        # It's emitted twice: once in the self.namespace and in the parent namespace,
        # both with the same data, so we can just check one of them and the length.
        assert len(status_data1) == 3
        assert status_data1[0]["success"] == "created"
        created_message_id = status_data1[0]["id"]
        assert UUID(created_message_id)
        assert status_data1[1]["success"] == "linked"
        assert status_data1[1]["id"] == str(created_message_id)
        assert status_data1[1]["parent_id"] == str(question.id)
        assert not status_data1[1]["inherit"]
        assert status_data1[1]["order"] == 1
        assert status_data1[2]["success"] == "shared"
        assert status_data1[2]["id"] == str(created_message_id)

        # Parent-room members are notified even without inherit; their re-read of
        # the message is then rejected by the CRUD read authorization.
        assert len(status_data2) == 1
        assert status_data2[0]["success"] == "linked"
        assert status_data2[0]["id"] == str(created_message_id)
        assert status_data2[0]["inherit"] is False

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_emit_message_to_question_and_other_user_without_access_to_question_in_message_namespace_and_common_parent_id_room_does_not_get_status_linked(
        self,
        socketio_test_client,
        session_ids,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test that read returns children of a question."""

        connection1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        connection2 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[1],
        )
        current_user1 = await connection1.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user1,
        )

        await connection1.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection2.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection1.client.sleep(0.2)

        # Create one message
        message = one_test_message.copy()
        await connection1.client.emit(
            "submit",
            {"payload": {**message}, "parent_id": str(question.id), "inherit": True},
            namespace=self.namespace_path,
        )
        await connection1.client.sleep(0.5)

        # Check transferred events
        status_data1 = connection1.responses("status", self.namespace_path)
        status_data2 = connection2.responses("status", self.namespace_path)

        # It's emitted twice: once in the self.namespace and in the parent namespace,
        # both with the same data, so we can just check one of them and the length.
        assert len(status_data1) == 3
        assert status_data1[0]["success"] == "created"
        created_message_id = status_data1[0]["id"]
        assert UUID(created_message_id)
        assert status_data1[1]["success"] == "linked"
        assert status_data1[1]["id"] == str(created_message_id)
        assert status_data1[1]["parent_id"] == str(question.id)
        assert status_data1[1]["inherit"]
        assert status_data1[1]["order"] == 1
        assert status_data1[2]["success"] == "shared"
        assert status_data1[2]["id"] == str(created_message_id)

        # A parent-scoped connection is not in the unscoped room, and the denied
        # parent room admission keeps `linked` away as well.
        assert status_data2 == []

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [[session_id_user1_read_write_socketio]],
        indirect=True,
    )
    async def test_create_announces_shared_to_unscoped_but_not_to_other_parent_scoped_connections(
        self,
        socketio_test_client,
        session_ids,
        add_one_test_resource,
    ):
        """Out-of-tree creates reach unscoped connections only."""
        submitter, scoped_elsewhere, unscoped = [
            await socketio_test_client(
                client_config=self.client_config(),
                session_id=session_ids[0],
            )
            for _ in range(3)
        ]
        current_user = await submitter.current_user()
        question_in_scope = await add_one_test_resource(
            QuestionCRUD, one_test_question, current_user
        )
        other_question = await add_one_test_resource(
            QuestionCRUD, one_test_question, current_user
        )

        await submitter.connect(query_parameters={"parent-id": str(other_question.id)})
        await scoped_elsewhere.connect(
            query_parameters={"parent-id": str(question_in_scope.id)}
        )
        await unscoped.connect()
        await submitter.client.sleep(0.2)

        await submitter.client.emit(
            "submit",
            {"payload": {**one_test_message}, "parent_id": str(other_question.id)},
            namespace=self.namespace_path,
        )
        await submitter.client.sleep(0.5)

        created_id = submitter.responses("status", self.namespace_path)[0]["id"]
        assert scoped_elsewhere.responses("status", self.namespace_path) == []
        assert unscoped.responses("status", self.namespace_path) == [
            {"success": "shared", "id": created_id}
        ]

    # TBD: move those general functionality tests to protected_resource tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [
                session_id_user1_read_write_socketio,
                session_id_user2_read_write_socketio,
            ],
        ],
        indirect=True,
    )
    async def test_emit_message_to_question_and_other_user_in_question_namespace_subscribed_to_parent_id_there_gets_status_linked(
        self,
        socketio_test_client,
        session_ids,
        add_one_test_resource,
        add_one_test_access_policy,
    ):
        """Test that read returns children of a question."""

        connection1 = await socketio_test_client(
            client_config=self.client_config(),
            session_id=session_ids[0],
        )
        client_config2 = self.client_config()
        client_config2[0]["namespace"] = "/question"
        connection2 = await socketio_test_client(
            client_config=client_config2,
            session_id=session_ids[1],
        )
        current_user1 = await connection1.current_user()
        current_user2 = await connection2.current_user()

        # Create one question
        question = await add_one_test_resource(
            QuestionCRUD,
            one_test_question,
            current_user1,
        )

        # User 1 shares the question with user 2 with read access.
        await add_one_test_access_policy(
            {
                "resource_id": str(question.id),
                "identity_id": current_user2.user_id,
                "action": Action.read,
            },
            current_user1,
            Question,
        )

        await connection1.connect(
            query_parameters={
                "request-access-data": True,
                "parent-id": str(question.id),
            }
        )
        await connection2.connect(
            query_parameters={
                "request-access-data": True,
            }
        )
        await connection2.client.emit(
            "subscribe",
            {"entity_ids": [str(question.id)]},
            namespace="/question",
        )
        await connection1.client.sleep(0.2)

        # Create one message
        message = one_test_message.copy()
        await connection1.client.emit(
            "submit",
            {"payload": {**message}, "parent_id": str(question.id), "inherit": True},
            namespace=self.namespace_path,
        )
        await connection1.client.sleep(0.5)

        # Check transferred events
        status_data1 = connection1.responses("status", self.namespace_path)
        status_data2 = connection2.responses("status", "/question")

        # It's emitted twice: once in the self.namespace and in the parent namespace,
        # both with the same data, so we can just check one of them and the length.
        assert len(status_data1) == 3
        assert status_data1[0]["success"] == "created"
        created_message_id = status_data1[0]["id"]
        assert UUID(created_message_id)
        assert status_data1[1]["success"] == "linked"
        assert status_data1[1]["id"] == str(created_message_id)
        assert status_data1[1]["parent_id"] == str(question.id)
        assert status_data1[1]["inherit"]
        assert status_data1[1]["order"] == 1
        assert status_data1[2]["success"] == "shared"
        assert status_data1[2]["id"] == str(created_message_id)

        assert len(status_data2) == 1
        assert status_data2[0]["success"] == "linked"
        assert status_data2[0]["parent_id"] == str(question.id)
        assert status_data2[0]["inherit"]
        assert status_data2[0]["order"] == 1


class TestNumerical(BaseSocketIOTest):
    """Test suite for Numerical SocketIO namespace."""

    namespace_path = "/numerical"
    crud = NumericalCRUD
    model = Numerical
    _test_data_single = one_test_numerical
    _test_data_many = many_test_numericals
    _test_data_update = numerical_update_data
    _parent_model = Question

    # Submit Create Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_submit_create_with_parent_success(
        self,
        socketio_test_client,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful numerical creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            session_ids,
            access_to_one_parent,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_with_parent_success(
        self,
        socketio_test_client,
        access_to_one_parent,
    ):
        """Test successful question creation."""
        await super().run_submit_create_success(
            socketio_test_client,
            access_to_one_parent=access_to_one_parent,
        )

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
        ],
        indirect=True,
    )
    @pytest.mark.anyio
    async def test_submit_create_without_parent_success(
        self,
        socketio_test_client,
    ):
        """Test successful numerical creation without a parent."""
        await super().run_submit_create_success(
            socketio_test_client,
        )

    @pytest.mark.anyio
    async def test_submit_create_public_without_parent_success(
        self,
        socketio_test_client,
    ):
        """Test successful public numerical creation without a parent."""
        await super().run_submit_create_success(
            socketio_test_client,
        )

    # Submit Update Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_submit_update_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful numerical update."""
        await super().run_submit_update_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Delete Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_delete_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful numerical deletion."""
        await super().run_delete_success(
            socketio_test_client,
            add_one_test_resource,
            session_ids,
            access_to_one_parent,
        )

    # Share Tests
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "session_ids",
        [
            [session_id_admin_read_write_socketio],
            [session_id_user1_read_write_socketio],
            [session_id_linkedin_socketio],
        ],
        indirect=True,
    )
    async def test_share_success(
        self,
        socketio_test_client,
        add_one_test_resource,
        add_one_test_group,
        register_one_identity,
        session_ids,
        access_to_one_parent,
    ):
        """Test successful numerical sharing."""
        await super().run_share_success(
            socketio_test_client,
            add_one_test_resource,
            add_one_test_group,
            register_one_identity,
            session_ids,
            access_to_one_parent,
        )
