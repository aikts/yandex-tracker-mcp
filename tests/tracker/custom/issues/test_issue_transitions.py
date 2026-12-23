from typing import Any

import pytest
from aiohttp import ClientConnectionError
from aioresponses import aioresponses

from mcp_tracker.tracker.custom.client import TrackerClient
from mcp_tracker.tracker.custom.errors import IssueNotFound, TransitionUsersNotReplaced
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.issues import IssueTransition
from tests.aioresponses_utils import RequestCapture


@pytest.fixture
def sample_transition_data() -> dict[str, Any]:
    return {
        "self": "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions/start",
        "id": "start",
        "display": "Start Progress",
        "to": {
            "self": "https://api.tracker.yandex.net/v3/statuses/2",
            "id": "2",
            "key": "inProgress",
            "display": "In Progress",
        },
    }


@pytest.fixture
def sample_done_transition_data() -> dict[str, Any]:
    return {
        "self": "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions/close",
        "id": "close",
        "display": "Close Issue",
        "to": {
            "self": "https://api.tracker.yandex.net/v3/statuses/3",
            "id": "3",
            "key": "closed",
            "display": "Closed",
        },
    }


@pytest.fixture
def sample_statuses_data() -> list[dict[str, Any]]:
    return [
        {
            "self": "https://api.tracker.yandex.net/v3/statuses/1",
            "id": "1",
            "version": 1,
            "key": "open",
            "name": "Open",
            "order": 1,
            "type": "new",
        },
        {
            "self": "https://api.tracker.yandex.net/v3/statuses/2",
            "id": "2",
            "version": 1,
            "key": "inProgress",
            "name": "In Progress",
            "order": 2,
            "type": "inProgress",
        },
        {
            "self": "https://api.tracker.yandex.net/v3/statuses/3",
            "id": "3",
            "version": 1,
            "key": "closed",
            "name": "Closed",
            "order": 3,
            "type": "done",
        },
    ]


class TestIssueGetTransitions:
    async def test_success(
        self, tracker_client: TrackerClient, sample_transition_data: dict[str, Any]
    ) -> None:
        transitions_response = [sample_transition_data]

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )

            result = await tracker_client.issue_get_transitions("TEST-123")

            assert isinstance(result, list)
            assert len(result) == 1
            assert isinstance(result[0], IssueTransition)
            assert result[0].id == "start"
            assert result[0].display == "Start Progress"
            assert result[0].to is not None
            assert result[0].to.key == "inProgress"

    async def test_with_auth(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
        yandex_auth: YandexAuth,
    ) -> None:
        transitions_response = [sample_transition_data]
        capture = RequestCapture(payload=transitions_response)

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                callback=capture.callback,
            )

            result = await tracker_client.issue_get_transitions(
                "TEST-123", auth=yandex_auth
            )

            assert isinstance(result, list)
            assert len(result) == 1

        capture.assert_called_once()
        capture.last_request.assert_headers(
            {
                "Authorization": "OAuth auth-token",
                "X-Org-ID": "auth-org",
            }
        )

    async def test_not_found(self, tracker_client: TrackerClient) -> None:
        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/NOTFOUND-123/transitions",
                status=404,
            )

            with pytest.raises(IssueNotFound) as exc_info:
                await tracker_client.issue_get_transitions("NOTFOUND-123")

            assert exc_info.value.issue_id == "NOTFOUND-123"

    async def test_multiple_transitions(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
    ) -> None:
        transitions_response = [sample_transition_data, sample_done_transition_data]

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )

            result = await tracker_client.issue_get_transitions("TEST-123")

            assert isinstance(result, list)
            assert len(result) == 2
            assert all(isinstance(t, IssueTransition) for t in result)
            assert result[0].id == "start"
            assert result[1].id == "close"


class TestIssueExecuteTransition:
    async def test_success_minimal(
        self, tracker_client: TrackerClient, sample_transition_data: dict[str, Any]
    ) -> None:
        transitions_response = [sample_transition_data]
        capture = RequestCapture(payload=transitions_response)

        with aioresponses() as m:
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/start/_execute",
                callback=capture.callback,
            )

            result = await tracker_client.issue_execute_transition("TEST-123", "start")

            assert isinstance(result, list)
            assert len(result) == 1
            assert isinstance(result[0], IssueTransition)

        capture.assert_called_once()
        capture.last_request.assert_json_body({})

    async def test_success_with_comment(
        self, tracker_client: TrackerClient, sample_transition_data: dict[str, Any]
    ) -> None:
        transitions_response = [sample_transition_data]
        capture = RequestCapture(payload=transitions_response)

        with aioresponses() as m:
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/start/_execute",
                callback=capture.callback,
            )

            result = await tracker_client.issue_execute_transition(
                "TEST-123",
                "start",
                comment="Starting work on this issue",
            )

            assert isinstance(result, list)

        capture.assert_called_once()
        capture.last_request.assert_json_field("comment", "Starting work on this issue")

    async def test_success_with_fields(
        self, tracker_client: TrackerClient, sample_transition_data: dict[str, Any]
    ) -> None:
        transitions_response = [sample_transition_data]
        capture = RequestCapture(payload=transitions_response)

        with aioresponses() as m:
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/start/_execute",
                callback=capture.callback,
            )

            result = await tracker_client.issue_execute_transition(
                "TEST-123",
                "start",
                fields={"resolution": "fixed", "customField": "value"},
            )

            assert isinstance(result, list)

        capture.assert_called_once()
        body = capture.last_request.get_json_body()
        assert body["resolution"] == "fixed"
        assert body["customField"] == "value"

    async def test_with_auth(
        self,
        tracker_client_no_org: TrackerClient,
        sample_transition_data: dict[str, Any],
        yandex_auth: YandexAuth,
    ) -> None:
        transitions_response = [sample_transition_data]
        capture = RequestCapture(payload=transitions_response)

        with aioresponses() as m:
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/start/_execute",
                callback=capture.callback,
            )

            result = await tracker_client_no_org.issue_execute_transition(
                "TEST-123",
                "start",
                auth=yandex_auth,
            )

            assert isinstance(result, list)

        capture.assert_called_once()
        capture.last_request.assert_headers(
            {
                "Authorization": "OAuth auth-token",
                "X-Org-ID": "auth-org",
            }
        )

    async def test_not_found(self, tracker_client: TrackerClient) -> None:
        with aioresponses() as m:
            m.post(
                "https://api.tracker.yandex.net/v3/issues/NOTFOUND-123/transitions/start/_execute",
                status=404,
            )

            with pytest.raises(IssueNotFound) as exc_info:
                await tracker_client.issue_execute_transition("NOTFOUND-123", "start")

            assert exc_info.value.issue_id == "NOTFOUND-123"


OWNER = 1000
CALLER = 42
COLLEAGUE = 7


def change(field: str, before: Any, after: Any) -> dict[str, Any]:
    def reference(value: Any) -> Any:
        if isinstance(value, list):
            return [reference(item) for item in value]
        return {"id": str(value), "display": f"User {value}"} if value else None

    return {
        "field": {"id": field, "display": field},
        "from": reference(before),
        "to": reference(after),
    }


def entry(
    *fields: dict[str, Any], by: int = OWNER, type: str = "IssueWorkflow"
) -> dict[str, Any]:
    return {
        "id": "6b2c",
        "type": type,
        "updatedBy": {"id": str(by), "display": f"User {by}"},
        "fields": [*fields, {"field": {"id": "statusType", "display": "Type"}}],
    }


class TestTransitionOnBehalfOf:
    ISSUE_URL = "https://api.tracker.yandex.net/v3/issues/TEST-123"

    def mock_transition(self, m: aioresponses, *changelog: dict[str, Any]) -> None:
        m.post(f"{self.ISSUE_URL}/transitions/close/_execute", payload=[])
        m.get(f"{self.ISSUE_URL}/changelog?sort=desc", payload=list(changelog))
        m.get(
            "https://api.tracker.yandex.net/v3/myself",
            payload={"uid": OWNER, "login": "robot"},
        )

    async def test_caller_replaces_the_token_owner_in_every_field_the_transition_filled(
        self, tracker_client: TrackerClient, sample_issue_data: dict[str, Any]
    ) -> None:
        update = RequestCapture(payload=sample_issue_data)

        with aioresponses() as m:
            self.mock_transition(
                m,
                entry(
                    change("status", 1, 2),
                    change("assignee", None, OWNER),
                    change("qaEngineer", COLLEAGUE, OWNER),
                    change("6b2c3528--testers", [COLLEAGUE], [COLLEAGUE, OWNER]),
                ),
            )
            m.patch(self.ISSUE_URL, callback=update.callback)

            await tracker_client.issue_execute_transition(
                "TEST-123", "close", on_behalf_of=CALLER
            )

        update.assert_called_once()
        update.last_request.assert_json_body(
            {
                "assignee": CALLER,
                "qaEngineer": CALLER,
                "6b2c3528--testers": {"add": [CALLER], "remove": [OWNER]},
            }
        )

    @pytest.mark.parametrize(
        ("changelog", "fields"),
        [
            ([entry(change("status", 1, 2))], None),
            ([entry(change("assignee", None, COLLEAGUE))], None),
            ([entry(change("testers", [OWNER], [OWNER, COLLEAGUE]))], None),
            ([entry(change("assignee", None, OWNER))], {"assignee": OWNER}),
            (
                [
                    entry(change("assignee", OWNER, COLLEAGUE), type="IssueUpdated"),
                    entry(change("assignee", None, OWNER)),
                ],
                None,
            ),
            (
                [
                    entry(change("status", 1, 2)),
                    entry(change("assignee", None, OWNER)),
                ],
                None,
            ),
            ([entry(change("assignee", None, OWNER), type="IssueUpdated")], None),
        ],
        ids=[
            "no-user-field",
            "colleague-assigned",
            "owner-was-in-the-list",
            "passed-by-the-caller",
            "reassigned-by-a-trigger",
            "older-transition",
            "not-a-transition",
        ],
    )
    async def test_fields_the_transition_did_not_give_to_the_token_owner_stay(
        self,
        tracker_client: TrackerClient,
        sample_issue_data: dict[str, Any],
        changelog: list[dict[str, Any]],
        fields: dict[str, Any] | None,
    ) -> None:
        update = RequestCapture(payload=sample_issue_data)

        with aioresponses() as m:
            self.mock_transition(m, *changelog)
            m.patch(self.ISSUE_URL, callback=update.callback)

            await tracker_client.issue_execute_transition(
                "TEST-123", "close", fields=fields, on_behalf_of=CALLER
            )

        update.assert_request_count(0)

    @pytest.mark.parametrize(
        ("changelog", "body"),
        [
            (
                [
                    entry(
                        change("testers", [OWNER], [OWNER, COLLEAGUE]),
                        type="IssueUpdated",
                    ),
                    entry(change("testers", [], [OWNER])),
                ],
                {"testers": {"add": [CALLER], "remove": [OWNER]}},
            ),
            (
                [
                    entry(change("status", 2, 3), by=COLLEAGUE),
                    entry(change("assignee", None, OWNER)),
                ],
                {"assignee": CALLER},
            ),
        ],
        ids=["trigger-extended-the-list", "colleague-moved-it-again"],
    )
    async def test_caller_replaces_the_token_owner_despite_later_changes(
        self,
        tracker_client: TrackerClient,
        sample_issue_data: dict[str, Any],
        changelog: list[dict[str, Any]],
        body: dict[str, Any],
    ) -> None:
        update = RequestCapture(payload=sample_issue_data)

        with aioresponses() as m:
            self.mock_transition(m, *changelog)
            m.patch(self.ISSUE_URL, callback=update.callback)

            await tracker_client.issue_execute_transition(
                "TEST-123", "close", on_behalf_of=CALLER
            )

        update.assert_called_once()
        update.last_request.assert_json_body(body)

    async def test_token_owner_acting_for_themselves_stays_in_a_list(
        self, tracker_client: TrackerClient, sample_issue_data: dict[str, Any]
    ) -> None:
        update = RequestCapture(payload=sample_issue_data)

        with aioresponses() as m:
            self.mock_transition(m, entry(change("testers", [], [OWNER])))
            m.patch(self.ISSUE_URL, callback=update.callback)

            await tracker_client.issue_execute_transition(
                "TEST-123", "close", on_behalf_of=OWNER
            )

        update.assert_request_count(0)

    @pytest.mark.parametrize(
        ("failure", "reason"),
        [
            (
                {
                    "status": 422,
                    "payload": {"errorMessages": ["User has no access to the queue"]},
                },
                "User has no access to the queue",
            ),
            ({"exception": ClientConnectionError("reset by peer")}, "reset by peer"),
        ],
        ids=["refused", "connection-lost"],
    )
    async def test_failed_replacement_is_reported_as_a_finished_transition(
        self,
        tracker_client: TrackerClient,
        failure: dict[str, Any],
        reason: str,
    ) -> None:
        with aioresponses() as m:
            self.mock_transition(m, entry(change("assignee", None, OWNER)))
            m.patch(self.ISSUE_URL, **failure)

            with pytest.raises(TransitionUsersNotReplaced) as exc_info:
                await tracker_client.issue_execute_transition(
                    "TEST-123", "close", on_behalf_of=CALLER
                )

        assert "Do not repeat the transition" in str(exc_info.value)
        assert reason in str(exc_info.value)

    async def test_closing_replaces_the_token_owner_too(
        self,
        tracker_client: TrackerClient,
        sample_issue_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
        sample_statuses_data: list[dict[str, Any]],
    ) -> None:
        update = RequestCapture(payload=sample_issue_data)

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=[sample_done_transition_data],
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=sample_statuses_data,
            )
            self.mock_transition(m, entry(change("assignee", None, OWNER)))
            m.patch(self.ISSUE_URL, callback=update.callback)

            await tracker_client.issue_close("TEST-123", "fixed", on_behalf_of=CALLER)

        update.assert_called_once()


class TestIssueClose:
    async def test_success(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
        sample_statuses_data: list[dict[str, Any]],
    ) -> None:
        transitions_response = [sample_transition_data, sample_done_transition_data]
        execute_capture = RequestCapture(payload=[sample_done_transition_data])

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=sample_statuses_data,
            )
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/close/_execute",
                callback=execute_capture.callback,
            )

            result = await tracker_client.issue_close("TEST-123", "fixed")

            assert isinstance(result, list)
            assert len(result) == 1

        execute_capture.assert_called_once()
        body = execute_capture.last_request.get_json_body()
        assert body["resolution"] == "fixed"

    async def test_success_with_comment(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
        sample_statuses_data: list[dict[str, Any]],
    ) -> None:
        transitions_response = [sample_transition_data, sample_done_transition_data]
        execute_capture = RequestCapture(payload=[sample_done_transition_data])

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=sample_statuses_data,
            )
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/close/_execute",
                callback=execute_capture.callback,
            )

            result = await tracker_client.issue_close(
                "TEST-123",
                "fixed",
                comment="Closing this issue",
            )

            assert isinstance(result, list)

        execute_capture.assert_called_once()
        body = execute_capture.last_request.get_json_body()
        assert body["comment"] == "Closing this issue"
        assert body["resolution"] == "fixed"

    async def test_success_with_fields(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
        sample_statuses_data: list[dict[str, Any]],
    ) -> None:
        transitions_response = [sample_transition_data, sample_done_transition_data]
        execute_capture = RequestCapture(payload=[sample_done_transition_data])

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=sample_statuses_data,
            )
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/close/_execute",
                callback=execute_capture.callback,
            )

            result = await tracker_client.issue_close(
                "TEST-123",
                "fixed",
                fields={"customField": "value"},
            )

            assert isinstance(result, list)

        execute_capture.assert_called_once()
        body = execute_capture.last_request.get_json_body()
        assert body["resolution"] == "fixed"
        assert body["customField"] == "value"

    async def test_no_done_transition_raises_error(
        self,
        tracker_client: TrackerClient,
        sample_transition_data: dict[str, Any],
    ) -> None:
        # Only provide a transition to "inProgress" status (not "done" type)
        transitions_response = [sample_transition_data]
        statuses_response = [
            {
                "self": "https://api.tracker.yandex.net/v3/statuses/1",
                "id": "1",
                "version": 1,
                "key": "open",
                "name": "Open",
                "order": 1,
                "type": "new",
            },
            {
                "self": "https://api.tracker.yandex.net/v3/statuses/2",
                "id": "2",
                "version": 1,
                "key": "inProgress",
                "name": "In Progress",
                "order": 2,
                "type": "inProgress",
            },
        ]

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=statuses_response,
            )

            with pytest.raises(ValueError) as exc_info:
                await tracker_client.issue_close("TEST-123", "fixed")

            assert "No transition to a 'done' status found" in str(exc_info.value)

    async def test_with_auth(
        self,
        tracker_client_no_org: TrackerClient,
        sample_transition_data: dict[str, Any],
        sample_done_transition_data: dict[str, Any],
        sample_statuses_data: list[dict[str, Any]],
        yandex_auth_cloud: YandexAuth,
    ) -> None:
        transitions_response = [sample_transition_data, sample_done_transition_data]
        execute_capture = RequestCapture(payload=[sample_done_transition_data])

        with aioresponses() as m:
            m.get(
                "https://api.tracker.yandex.net/v2/issues/TEST-123/transitions",
                payload=transitions_response,
            )
            m.get(
                "https://api.tracker.yandex.net/v3/statuses",
                payload=sample_statuses_data,
            )
            m.post(
                "https://api.tracker.yandex.net/v3/issues/TEST-123/transitions/close/_execute",
                callback=execute_capture.callback,
            )

            result = await tracker_client_no_org.issue_close(
                "TEST-123",
                "fixed",
                auth=yandex_auth_cloud,
            )

            assert isinstance(result, list)

        execute_capture.assert_called_once()
        execute_capture.last_request.assert_headers(
            {
                "Authorization": "OAuth auth-token",
                "X-Cloud-Org-ID": "cloud-org",
            }
        )
