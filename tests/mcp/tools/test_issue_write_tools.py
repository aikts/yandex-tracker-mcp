import datetime
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx2
import pytest
from mcp import Client
from mcp.client import ClientRequestContext
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import Context, Elicit, MCPServer
from mcp.types import (
    CallToolResult,
    ClientCapabilities,
    ElicitationCapability,
    ElicitRequestParams,
    ElicitResult,
    FormElicitationCapability,
    InputRequiredResult,
    TextContent,
    UrlElicitationCapability,
)
from pydantic import SecretStr

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.server import create_mcp_server
from mcp_tracker.mcp.tools import _attachment_file
from mcp_tracker.mcp.tools.issue_write import IssueMoveOptions, _move_options_resolver
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.inputs import (
    IssueComponentRef,
    IssueFollowerRef,
)
from mcp_tracker.tracker.proto.types.issues import (
    ChecklistItem,
    Issue,
    IssueAttachment,
    IssueComment,
    IssueLink,
    IssueTransition,
    Worklog,
)
from mcp_tracker.tracker.proto.types.queues import Queue
from tests.mcp.conftest import (
    get_tool_result_content,
    make_test_lifespan,
    safe_client_session,
)

# The shapes a client can declare `elicitation` in, oldest first: a bare `{}`
# predates the form/url modes and means form support.
_CAPS_BARE = ClientCapabilities(elicitation=ElicitationCapability())
_CAPS_FORM = ClientCapabilities(
    elicitation=ElicitationCapability(form=FormElicitationCapability())
)
_CAPS_URL_ONLY = ClientCapabilities(
    elicitation=ElicitationCapability(url=UrlElicitationCapability())
)
_CAPS_FORM_AND_URL = ClientCapabilities(
    elicitation=ElicitationCapability(
        form=FormElicitationCapability(), url=UrlElicitationCapability()
    )
)


def _elicitation_callback(result: ElicitResult):
    """Build a client elicitation callback that always returns ``result``."""

    async def callback(
        context: ClientRequestContext,
        params: ElicitRequestParams,
    ) -> ElicitResult:
        return result

    return callback


def error_text(result: CallToolResult) -> str:
    """The message of a tool call that failed."""
    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


@asynccontextmanager
async def elicit_client_session(
    mcp_server: MCPServer[AppContext],
    result: ElicitResult,
) -> AsyncIterator[Client]:
    """Connected client that answers elicitations with ``result``.

    On the modern (2026-07-28) connection `Client` drives the
    `InputRequiredResult` rounds itself: `call_tool` returns a plain
    `CallToolResult` once the elicitation has been answered.
    """
    async with safe_client_session(
        mcp_server, elicitation_callback=_elicitation_callback(result)
    ) as client:
        yield client


class TestIssueExecuteTransition:
    async def test_executes_transition(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_execute_transition.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_execute_transition",
            {"issue_id": "TEST-123", "transition_id": "start_progress"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_execute_transition.assert_called_once()
        content = get_tool_result_content(result)
        assert isinstance(content, list)
        assert len(content) == len(sample_transitions)
        assert content[0]["id"] == sample_transitions[0].id

    async def test_with_comment(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_execute_transition.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_execute_transition",
            {
                "issue_id": "TEST-123",
                "transition_id": "start_progress",
                "comment": "Starting work on this issue",
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_execute_transition.call_args.kwargs
        assert call_kwargs["comment"] == "Starting work on this issue"
        content = get_tool_result_content(result)
        assert len(content) == len(sample_transitions)

    async def test_with_fields(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_execute_transition.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_execute_transition",
            {
                "issue_id": "TEST-123",
                "transition_id": "resolve",
                "fields": {"resolution": "fixed"},
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_execute_transition.call_args.kwargs
        assert call_kwargs["fields"] == {"resolution": "fixed"}
        content = get_tool_result_content(result)
        assert isinstance(content, list)

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_execute_transition",
            {"issue_id": "RESTRICTED-123", "transition_id": "start_progress"},
        )

        assert result.is_error
        mock_issues_protocol.issue_execute_transition.assert_not_called()


class TestIssueClose:
    async def test_closes_issue(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_close.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_close",
            {"issue_id": "TEST-123", "resolution_id": "fixed"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_close.assert_called_once()
        content = get_tool_result_content(result)
        assert isinstance(content, list)
        assert len(content) == len(sample_transitions)

    async def test_with_comment(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_close.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_close",
            {
                "issue_id": "TEST-123",
                "resolution_id": "fixed",
                "comment": "Issue resolved successfully",
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_close.call_args.kwargs
        assert call_kwargs["comment"] == "Issue resolved successfully"
        content = get_tool_result_content(result)
        assert len(content) == len(sample_transitions)

    async def test_with_additional_fields(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_transitions: list[IssueTransition],
    ) -> None:
        mock_issues_protocol.issue_close.return_value = sample_transitions

        result = await client_session.call_tool(
            "issue_close",
            {
                "issue_id": "TEST-123",
                "resolution_id": "fixed",
                "fields": {"assignee": "user123"},
            },
        )

        assert not result.is_error
        content = get_tool_result_content(result)
        assert isinstance(content, list)


class TestIssueCreate:
    @pytest.mark.parametrize(
        "destination", ["READONLY", {"key": "READONLY"}, {"id": "42", "key": "TEST"}]
    )
    async def test_checks_effective_queue_before_writing(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
        mock_queues_protocol: AsyncMock,
        destination: object,
    ) -> None:
        mock_queues_protocol.queue_get.return_value = Queue.model_construct(
            key="READONLY"
        )
        result = await client_session_with_read_only_queues.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "fields": {"queue": destination},
                "summary": "Report",
                "attachment_ids": ["1"],
            },
        )
        assert result.is_error
        assert "read-only" in error_text(result)
        mock_issues_protocol.issue_create.assert_not_awaited()

    @pytest.mark.parametrize("destination", [42, "42", {"id": 42}])
    async def test_sends_the_resolved_allowed_key(
        self,
        client_session_with_limits: Client,
        mock_queues_protocol: AsyncMock,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
        destination: object,
    ) -> None:
        mock_queues_protocol.queue_get.return_value = Queue.model_construct(
            key="ALLOWED"
        )
        mock_issues_protocol.issue_create.return_value = sample_issue
        result = await client_session_with_limits.call_tool(
            "issue_create",
            {
                "queue": "OTHER",
                "fields": {"queue": destination, "priority": "minor"},
                "summary": "Report",
                "attachment_ids": ["1"],
            },
        )
        assert not result.is_error
        mock_queues_protocol.queue_get.assert_awaited_once_with("42", auth=YandexAuth())
        args = mock_issues_protocol.issue_create.call_args.kwargs
        assert args["queue"] == "ALLOWED"
        assert args["fields"] == {"priority": "minor"}
        assert args["attachment_ids"] == ["1"]

    async def test_unrestricted_queue_override_needs_no_lookup(
        self,
        client_session: Client,
        mock_queues_protocol: AsyncMock,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue
        fields = {"queue": {"id": 42}}
        result = await client_session.call_tool(
            "issue_create", {"queue": "TEST", "fields": fields, "summary": "Report"}
        )
        assert not result.is_error
        mock_queues_protocol.queue_get.assert_not_awaited()
        assert mock_issues_protocol.issue_create.call_args.kwargs["fields"] == fields

    async def test_creates_issue(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {"queue": "TEST", "summary": "New test issue"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_create.assert_called_once()
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["key"] == sample_issue.key
        assert content["summary"] == sample_issue.summary

    async def test_with_all_parameters(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "summary": "New test issue",
                "description": "Detailed description",
                "type": 1,
                "assignee": "user123",
                "priority": "normal",
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_create.assert_called_once()
        content = get_tool_result_content(result)
        assert content["key"] == sample_issue.key

    async def test_passes_reference_fields_as_models(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        """Followers and components reach the client in the same shape as in issue_update."""
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "summary": "New test issue",
                "followers": [{"id": "8000000000000034"}],
                "components": [{"id": 694}],
                "tags": ["tag1"],
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_create.call_args.kwargs
        assert call_kwargs["followers"] == [IssueFollowerRef(id="8000000000000034")]
        assert call_kwargs["components"] == [IssueComponentRef(id=694)]
        assert call_kwargs["tags"] == ["tag1"]

    async def test_passes_deadline_as_date(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {"queue": "TEST", "summary": "New test issue", "deadline": "2026-12-05"},
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_create.call_args.kwargs
        assert call_kwargs["deadline"] == datetime.date(2026, 12, 5)

    async def test_rejects_ambiguous_component_reference(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "summary": "New test issue",
                "components": [{"id": 694, "name": "Backend"}],
            },
        )

        assert result.is_error
        mock_issues_protocol.issue_create.assert_not_called()

    async def test_with_custom_fields(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "summary": "New test issue",
                "fields": {"customField": "custom value"},
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_create.assert_called_once()
        content = get_tool_result_content(result)
        assert isinstance(content, dict)

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_create",
            {"queue": "RESTRICTED", "summary": "New issue"},
        )

        assert result.is_error
        mock_issues_protocol.issue_create.assert_not_called()


class TestIssueUpdate:
    async def test_updates_summary(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {"issue_id": "TEST-123", "summary": "Updated summary"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_update.assert_called_once()
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["key"] == sample_issue.key

    async def test_updates_description(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {"issue_id": "TEST-123", "description": "Updated description"},
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update.call_args.kwargs
        assert call_kwargs["description"] == "Updated description"
        content = get_tool_result_content(result)
        assert content["key"] == sample_issue.key

    async def test_updates_multiple_fields(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {
                "issue_id": "TEST-123",
                "summary": "Updated summary",
                "description": "Updated description",
                "tags": ["new-tag"],
            },
        )

        assert not result.is_error
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["key"] == sample_issue.key

    async def test_passes_deadline_as_date(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {"issue_id": "TEST-123", "deadline": "2026-12-05"},
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update.call_args.kwargs
        assert call_kwargs["deadline"] == datetime.date(2026, 12, 5)

    async def test_with_version_for_optimistic_locking(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {"issue_id": "TEST-123", "summary": "Updated summary", "version": 5},
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update.call_args.kwargs
        assert call_kwargs["version"] == 5
        content = get_tool_result_content(result)
        assert content["key"] == sample_issue.key

    async def test_passes_reference_fields_as_models(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {
                "issue_id": "TEST-123",
                "assignee": "user123",
                "followers": [{"id": "8000000000000034"}],
                "components": [{"id": 694}],
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update.call_args.kwargs
        assert call_kwargs["assignee"] == "user123"
        assert call_kwargs["followers"] == [IssueFollowerRef(id="8000000000000034")]
        assert call_kwargs["components"] == [IssueComponentRef(id=694)]

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_update",
            {"issue_id": "RESTRICTED-123", "summary": "Updated summary"},
        )

        assert result.is_error
        mock_issues_protocol.issue_update.assert_not_called()


class TestIssueAddWorklog:
    async def test_adds_worklog(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_worklog: Worklog,
    ) -> None:
        mock_issues_protocol.issue_add_worklog.return_value = sample_worklog

        result = await client_session.call_tool(
            "issue_add_worklog",
            {"issue_id": "TEST-123", "duration": "PT1H", "comment": "Worked on task"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_add_worklog.assert_called_once()
        call_kwargs = mock_issues_protocol.issue_add_worklog.call_args.kwargs
        assert call_kwargs["duration"] == "PT1H"
        assert call_kwargs["comment"] == "Worked on task"
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["id"] == sample_worklog.id

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_add_worklog",
            {"issue_id": "RESTRICTED-123", "duration": "PT15M"},
        )

        assert result.is_error
        mock_issues_protocol.issue_add_worklog.assert_not_called()


class TestIssueUpdateWorklog:
    async def test_updates_worklog(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_worklog: Worklog,
    ) -> None:
        mock_issues_protocol.issue_update_worklog.return_value = sample_worklog

        result = await client_session.call_tool(
            "issue_update_worklog",
            {
                "issue_id": "TEST-123",
                "worklog_id": 10,
                "duration": "PT2H",
                "comment": "Updated",
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_update_worklog.assert_called_once()
        call_kwargs = mock_issues_protocol.issue_update_worklog.call_args.kwargs
        assert call_kwargs["duration"] == "PT2H"
        assert call_kwargs["comment"] == "Updated"
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["id"] == sample_worklog.id

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_update_worklog",
            {"issue_id": "RESTRICTED-123", "worklog_id": 10, "comment": "x"},
        )

        assert result.is_error
        mock_issues_protocol.issue_update_worklog.assert_not_called()


class TestIssueDeleteWorklog:
    async def test_deletes_worklog(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        mock_issues_protocol.issue_delete_worklog.return_value = None

        result = await client_session.call_tool(
            "issue_delete_worklog",
            {"issue_id": "TEST-123", "worklog_id": 10},
        )

        assert not result.is_error
        mock_issues_protocol.issue_delete_worklog.assert_called_once()
        call_args = mock_issues_protocol.issue_delete_worklog.call_args
        # Сигнатура: issue_delete_worklog(issue_id, worklog_id, *, auth=...)
        assert call_args.args[0] == "TEST-123"
        assert call_args.args[1] == 10

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_delete_worklog",
            {"issue_id": "RESTRICTED-123", "worklog_id": 10},
        )

        assert result.is_error
        mock_issues_protocol.issue_delete_worklog.assert_not_called()


class TestIssueAddComment:
    async def test_adds_comment(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_comment: IssueComment,
    ) -> None:
        mock_issues_protocol.issue_add_comment.return_value = sample_comment

        result = await client_session.call_tool(
            "issue_add_comment",
            {"issue_id": "TEST-123", "text": "Hello", "summonees": ["user123"]},
        )

        assert not result.is_error
        mock_issues_protocol.issue_add_comment.assert_called_once()
        call_kwargs = mock_issues_protocol.issue_add_comment.call_args.kwargs
        assert call_kwargs["text"] == "Hello"
        assert call_kwargs["summonees"] == ["user123"]
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["id"] == sample_comment.id

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_add_comment",
            {"issue_id": "RESTRICTED-123", "text": "x"},
        )

        assert result.is_error
        mock_issues_protocol.issue_add_comment.assert_not_called()


class TestIssueUpdateComment:
    async def test_updates_comment(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_comment: IssueComment,
    ) -> None:
        mock_issues_protocol.issue_update_comment.return_value = sample_comment

        result = await client_session.call_tool(
            "issue_update_comment",
            {
                "issue_id": "TEST-123",
                "comment_id": 10,
                "text": "Updated",
                "summonees": ["user123"],
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_update_comment.assert_called_once()
        call_kwargs = mock_issues_protocol.issue_update_comment.call_args.kwargs
        assert call_kwargs["text"] == "Updated"
        assert call_kwargs["summonees"] == ["user123"]
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["id"] == sample_comment.id

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_update_comment",
            {"issue_id": "RESTRICTED-123", "comment_id": 10, "text": "x"},
        )

        assert result.is_error
        mock_issues_protocol.issue_update_comment.assert_not_called()


class TestIssueDeleteComment:
    async def test_deletes_comment(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        mock_issues_protocol.issue_delete_comment.return_value = None

        result = await client_session.call_tool(
            "issue_delete_comment",
            {"issue_id": "TEST-123", "comment_id": 10},
        )

        assert not result.is_error
        mock_issues_protocol.issue_delete_comment.assert_called_once()
        call_args = mock_issues_protocol.issue_delete_comment.call_args
        # Сигнатура: issue_delete_comment(issue_id, comment_id, *, auth=...)
        assert call_args.args[0] == "TEST-123"
        assert call_args.args[1] == 10

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_delete_comment",
            {"issue_id": "RESTRICTED-123", "comment_id": 10},
        )

        assert result.is_error
        mock_issues_protocol.issue_delete_comment.assert_not_called()


class TestIssueAddLink:
    async def test_adds_link(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_link: IssueLink,
    ) -> None:
        mock_issues_protocol.issue_add_link.return_value = sample_link

        result = await client_session.call_tool(
            "issue_add_link",
            {
                "issue_id": "TEST-123",
                "relationship": "relates",
                "issue": "TEST-456",
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_add_link.assert_called_once()
        call_args = mock_issues_protocol.issue_add_link.call_args
        assert call_args.args[0] == "TEST-123"
        assert call_args.kwargs["relationship"] == "relates"
        assert call_args.kwargs["issue"] == "TEST-456"
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["id"] == sample_link.id

    async def test_invalid_relationship_raises_error(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session.call_tool(
            "issue_add_link",
            {
                "issue_id": "TEST-123",
                "relationship": "not-a-real-relationship",
                "issue": "TEST-456",
            },
        )

        assert result.is_error
        mock_issues_protocol.issue_add_link.assert_not_called()

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_add_link",
            {
                "issue_id": "RESTRICTED-123",
                "relationship": "relates",
                "issue": "TEST-456",
            },
        )

        assert result.is_error
        mock_issues_protocol.issue_add_link.assert_not_called()

    async def test_read_only_mode_tool_not_registered(
        self,
        client_session_read_only: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_read_only.call_tool(
            "issue_add_link",
            {
                "issue_id": "TEST-123",
                "relationship": "relates",
                "issue": "TEST-456",
            },
        )

        assert result.is_error


class TestIssueDeleteLink:
    async def test_deletes_link(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        mock_issues_protocol.issue_delete_link.return_value = None

        result = await client_session.call_tool(
            "issue_delete_link",
            {"issue_id": "TEST-123", "link_id": 10},
        )

        assert not result.is_error
        mock_issues_protocol.issue_delete_link.assert_called_once()
        call_args = mock_issues_protocol.issue_delete_link.call_args
        assert call_args.args[0] == "TEST-123"
        assert call_args.args[1] == 10

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_delete_link",
            {"issue_id": "RESTRICTED-123", "link_id": 10},
        )

        assert result.is_error
        mock_issues_protocol.issue_delete_link.assert_not_called()

    async def test_read_only_mode_tool_not_registered(
        self,
        client_session_read_only: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_read_only.call_tool(
            "issue_delete_link",
            {"issue_id": "TEST-123", "link_id": 10},
        )

        assert result.is_error


class TestIssueMoveToQueue:
    async def test_moves_issue(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        moved_issue = Issue.model_construct(key="NEWQUEUE-42", summary="Moved issue")
        mock_issues_protocol.issue_move.return_value = moved_issue

        result = await client_session.call_tool(
            "issue_move",
            {"issue_id": "TEST-123", "queue": "NEWQUEUE"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_move.assert_called_once()
        call_args = mock_issues_protocol.issue_move.call_args
        assert call_args.args[0] == "TEST-123"
        assert call_args.args[1] == "NEWQUEUE"
        content = get_tool_result_content(result)
        assert isinstance(content, dict)
        assert content["key"] == "NEWQUEUE-42"

    async def test_forwards_optional_flags(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        moved_issue = Issue.model_construct(key="NEWQUEUE-42", summary="Moved issue")
        mock_issues_protocol.issue_move.return_value = moved_issue

        result = await client_session.call_tool(
            "issue_move",
            {
                "issue_id": "TEST-123",
                "queue": "NEWQUEUE",
                "notify": False,
                "notify_author": True,
                "move_all_fields": True,
                "initial_status": True,
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_move.assert_called_once()
        call_args = mock_issues_protocol.issue_move.call_args
        assert call_args.kwargs["notify"] is False
        assert call_args.kwargs["notify_author"] is True
        assert call_args.kwargs["move_all_fields"] is True
        assert call_args.kwargs["initial_status"] is True

    async def test_optional_flags_default(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        moved_issue = Issue.model_construct(key="NEWQUEUE-42", summary="Moved issue")
        mock_issues_protocol.issue_move.return_value = moved_issue

        result = await client_session.call_tool(
            "issue_move",
            {"issue_id": "TEST-123", "queue": "NEWQUEUE"},
        )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_move.call_args
        assert call_args.kwargs["notify"] is True
        assert call_args.kwargs["notify_author"] is False
        assert call_args.kwargs["move_all_fields"] is False
        assert call_args.kwargs["initial_status"] is False

    async def test_restricted_source_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_move",
            {"issue_id": "RESTRICTED-123", "queue": "ALLOWED"},
        )

        assert result.is_error
        mock_issues_protocol.issue_move.assert_not_called()

    async def test_read_only_mode_tool_not_registered(
        self,
        client_session_read_only: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_read_only.call_tool(
            "issue_move",
            {"issue_id": "TEST-123", "queue": "NEWQUEUE"},
        )

        assert result.is_error

    async def test_elicitation_overrides_flags(
        self,
        mcp_server: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
    ) -> None:
        moved_issue = Issue.model_construct(key="NEWQUEUE-42", summary="Moved issue")
        mock_issues_protocol.issue_move.return_value = moved_issue
        accept = ElicitResult(
            action="accept",
            content={
                "notify": False,
                "notify_author": True,
                "move_all_fields": True,
                "initial_status": True,
            },
        )

        async with elicit_client_session(mcp_server, accept) as client:
            result = await client.call_tool(
                "issue_move",
                # Caller passes one set of values; the user's elicited answers win.
                {"issue_id": "TEST-123", "queue": "NEWQUEUE", "notify": True},
            )

        assert not result.is_error
        mock_issues_protocol.issue_move.assert_called_once()
        call_args = mock_issues_protocol.issue_move.call_args
        assert call_args.kwargs["notify"] is False
        assert call_args.kwargs["notify_author"] is True
        assert call_args.kwargs["move_all_fields"] is True
        assert call_args.kwargs["initial_status"] is True

    @pytest.mark.parametrize(
        ("mode", "version", "expected_notify"),
        [("legacy", "2025-11-25", True), ("auto", "2026-07-28", False)],
    )
    async def test_elicitation_over_stateless_http(
        self,
        mcp_server: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
        mode: str,
        version: str,
        expected_notify: bool,
    ) -> None:
        mock_issues_protocol.issue_move.return_value = Issue.model_construct(
            key="NEWQUEUE-42"
        )
        accept = ElicitResult(action="accept", content={"notify": False})
        app = mcp_server.streamable_http_app(stateless_http=True, json_response=True)

        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                headers={"Authorization": "Bearer request-token"},
            ) as http,
        ):
            transport = streamable_http_client(
                "http://127.0.0.1:8000/mcp?orgId=request-org", http_client=http
            )
            async with Client(
                transport,
                mode=mode,
                elicitation_callback=_elicitation_callback(accept),
                read_timeout_seconds=5,
            ) as client:
                assert client.session.protocol_version == version
                result = await client.call_tool(
                    "issue_move",
                    {
                        "issue_id": "TEST-123",
                        "queue": "NEWQUEUE",
                        "auth": {"token": "ignored"},
                    },
                )

        assert not result.is_error
        mock_issues_protocol.issue_move.assert_awaited_once_with(
            "TEST-123",
            "NEWQUEUE",
            notify=expected_notify,
            notify_author=False,
            move_all_fields=False,
            initial_status=False,
            auth=YandexAuth(org_id="request-org", token="request-token"),
        )

    async def test_confirm_move_on_another_replica(
        self,
        test_settings: Settings,
        mock_app_context: AppContext,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        test_settings.mcp_request_state_key = SecretStr("fixture-" * 5)
        lifespan = make_test_lifespan(mock_app_context)
        args = {"issue_id": "TEST-1", "queue": "NEW"}
        accepted = ElicitResult(action="accept", content={})
        mock_issues_protocol.issue_move.return_value = Issue.model_construct(
            key="NEW-2"
        )

        async with elicit_client_session(
            create_mcp_server(test_settings, lifespan), accepted
        ) as first:
            prompt = await first.session.call_tool(
                "issue_move", args, allow_input_required=True
            )
        assert isinstance(prompt, InputRequiredResult)
        assert prompt.request_state
        assert prompt.input_requests
        (question,) = prompt.input_requests
        mock_issues_protocol.issue_move.assert_not_awaited()

        async with elicit_client_session(
            create_mcp_server(test_settings, lifespan), accepted
        ) as second:
            result = await second.call_tool(
                "issue_move",
                args,
                request_state=prompt.request_state,
                input_responses={question: accepted},
            )
        assert not result.is_error
        mock_issues_protocol.issue_move.assert_awaited_once()

    async def test_elicitation_accept_empty_uses_seeded_values(
        self,
        mcp_server: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
    ) -> None:
        moved_issue = Issue.model_construct(key="NEWQUEUE-42", summary="Moved issue")
        mock_issues_protocol.issue_move.return_value = moved_issue
        # Empty content -> schema defaults, which are seeded from the caller's args.
        accept = ElicitResult(action="accept", content={})

        async with elicit_client_session(mcp_server, accept) as client:
            result = await client.call_tool(
                "issue_move",
                {
                    "issue_id": "TEST-123",
                    "queue": "NEWQUEUE",
                    "notify": False,
                    "move_all_fields": True,
                },
            )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_move.call_args
        assert call_args.kwargs["notify"] is False
        assert call_args.kwargs["notify_author"] is False
        assert call_args.kwargs["move_all_fields"] is True
        assert call_args.kwargs["initial_status"] is False

    async def test_elicitation_decline_aborts_move(
        self,
        mcp_server: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
    ) -> None:
        async with elicit_client_session(
            mcp_server, ElicitResult(action="decline")
        ) as client:
            result = await client.call_tool(
                "issue_move",
                {"issue_id": "TEST-123", "queue": "NEWQUEUE"},
            )

        assert result.is_error
        error = result.content[0]
        assert isinstance(error, TextContent)
        assert "cancelled by the user" in error.text
        mock_issues_protocol.issue_move.assert_not_called()

    async def test_elicitation_cancel_aborts_move(
        self,
        mcp_server: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
    ) -> None:
        async with elicit_client_session(
            mcp_server, ElicitResult(action="cancel")
        ) as client:
            result = await client.call_tool(
                "issue_move",
                {"issue_id": "TEST-123", "queue": "NEWQUEUE"},
            )

        assert result.is_error
        error = result.content[0]
        assert isinstance(error, TextContent)
        assert "cancelled by the user" in error.text
        mock_issues_protocol.issue_move.assert_not_called()

    async def test_resolved_options_stay_out_of_the_input_schema(
        self,
        mcp_server: MCPServer[AppContext],
    ) -> None:
        """`options` is filled by the resolver, not by the caller: dropping the
        `Resolve` annotation would expose an `ElicitationResult` to clients."""
        tools = await mcp_server.list_tools()
        tool = next(t for t in tools if t.name == "issue_move")

        assert "options" not in tool.input_schema["properties"]
        assert set(tool.input_schema["properties"]) == {
            "issue_id",
            "queue",
            "notify",
            "notify_author",
            "move_all_fields",
            "initial_status",
        }

    @pytest.mark.parametrize(
        ("protocol_version", "can_send_request", "capabilities", "asks"),
        [
            # Modern connection: the question rides the tool result, a bare
            # `elicitation: {}` (the pre-modes shape) counts as form support.
            ("2026-07-28", False, _CAPS_BARE, True),
            ("2026-07-28", False, _CAPS_FORM, True),
            ("2026-07-28", False, _CAPS_FORM_AND_URL, True),
            # Url-only elicitation cannot carry a form: the SDK would answer
            # `Elicit` with MISSING_REQUIRED_CLIENT_CAPABILITY.
            ("2026-07-28", False, _CAPS_URL_ONLY, False),
            ("2026-07-28", False, ClientCapabilities(), False),
            ("2026-07-28", False, None, False),
            # Legacy connection with a back-channel (stdio, stateful SSE): asked
            # through a standalone server->client request.
            ("2025-11-25", True, _CAPS_BARE, True),
            ("2025-06-18", True, _CAPS_FORM, True),
            # Legacy connection without one - the stateless / JSON-response
            # streamable-http this server runs: the SDK would raise
            # NoBackChannelError, so the passed values are used instead.
            ("2025-11-25", False, _CAPS_BARE, False),
            ("2025-11-25", False, _CAPS_FORM, False),
            (None, False, _CAPS_FORM, False),
            ("2025-11-25", True, _CAPS_URL_ONLY, False),
        ],
        ids=[
            "modern-bare",
            "modern-form",
            "modern-form-and-url",
            "modern-url-only",
            "modern-no-elicitation",
            "modern-no-capabilities",
            "legacy-back-channel-bare",
            "legacy-back-channel-form",
            "legacy-no-back-channel-bare",
            "legacy-no-back-channel-form",
            "no-version-no-back-channel",
            "legacy-url-only",
        ],
    )
    async def test_resolver_asks_only_when_the_client_can_be_asked(
        self,
        test_settings: Settings,
        protocol_version: str | None,
        can_send_request: bool,
        capabilities: ClientCapabilities | None,
        asks: bool,
    ) -> None:
        """The resolver returns `Elicit` only where the SDK could deliver it;
        anywhere else it hands back the caller's values, which the SDK takes
        without a capability check."""
        ctx = Mock(spec=Context)
        ctx.client_capabilities = capabilities
        ctx.protocol_version = protocol_version
        ctx.session = Mock(can_send_request=can_send_request)
        resolver = _move_options_resolver(test_settings)

        outcome = await resolver(
            ctx,
            issue_id="TEST-123",
            queue="NEWQUEUE",
            notify=False,
            notify_author=True,
            move_all_fields=True,
            initial_status=False,
        )

        if asks:
            assert isinstance(outcome, Elicit)
            # The form is seeded with the caller's values.
            assert outcome.schema.model_fields["notify"].default is False
            assert outcome.schema.model_fields["notify_author"].default is True
        else:
            assert outcome == IssueMoveOptions(
                notify=False,
                notify_author=True,
                move_all_fields=True,
                initial_status=False,
            )

    async def test_restricted_queue_is_refused_before_elicitation(
        self,
        mcp_server_with_queue_limits: MCPServer[AppContext],
        mock_issues_protocol: AsyncMock,
    ) -> None:
        """The access checks run in the resolver, so the user is not asked to
        confirm a move the server would reject anyway."""
        asked = False

        async def callback(
            context: ClientRequestContext,
            params: ElicitRequestParams,
        ) -> ElicitResult:
            nonlocal asked
            asked = True
            return ElicitResult(action="accept", content={})

        async with safe_client_session(
            mcp_server_with_queue_limits, elicitation_callback=callback
        ) as client:
            result = await client.call_tool(
                "issue_move",
                {"issue_id": "RESTRICTED-123", "queue": "ALLOWED"},
            )

        assert result.is_error
        assert not asked
        mock_issues_protocol.issue_move.assert_not_called()


class TestPerQueueReadOnlyAccess:
    """Per-queue read-only enforcement (TRACKER_READ_ONLY_QUEUES).

    The ``client_session_with_read_only_queues`` fixture marks the ``READONLY``
    queue as read-only while leaving other queues (e.g. ``TEST``) read-write.
    Write tools remain registered, but mutations targeting a read-only queue
    are rejected.
    """

    async def test_create_in_read_only_queue_rejected(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_read_only_queues.call_tool(
            "issue_create",
            {"queue": "READONLY", "summary": "Nope"},
        )

        assert result.is_error
        mock_issues_protocol.issue_create.assert_not_called()

    async def test_create_in_writable_queue_allowed(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session_with_read_only_queues.call_tool(
            "issue_create",
            {"queue": "TEST", "summary": "Fine"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_create.assert_called_once()

    async def test_update_in_read_only_queue_rejected(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_read_only_queues.call_tool(
            "issue_update",
            {"issue_id": "READONLY-1", "summary": "Nope"},
        )

        assert result.is_error
        mock_issues_protocol.issue_update.assert_not_called()

    async def test_update_in_writable_queue_allowed(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session_with_read_only_queues.call_tool(
            "issue_update",
            {"issue_id": "TEST-123", "summary": "Fine"},
        )

        assert not result.is_error
        mock_issues_protocol.issue_update.assert_called_once()

    async def test_add_comment_in_read_only_queue_rejected(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_read_only_queues.call_tool(
            "issue_add_comment",
            {"issue_id": "READONLY-1", "text": "Nope"},
        )

        assert result.is_error
        mock_issues_protocol.issue_add_comment.assert_not_called()

    async def test_move_to_read_only_target_queue_rejected(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_read_only_queues.call_tool(
            "issue_move",
            {"issue_id": "TEST-123", "queue": "READONLY"},
        )

        assert result.is_error
        mock_issues_protocol.issue_move.assert_not_called()


class TestWriteFieldsMap:
    """A key in `fields` that names a dedicated parameter used to crash the call
    with a raw TypeError from the client; it now reaches Tracker as an override."""

    async def test_fields_key_colliding_with_a_parameter_is_accepted(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update",
            {
                "issue_id": "TEST-1",
                "parent": {"key": "TEST-2"},
                "fields": {"parent": None},
            },
        )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_update.call_args
        assert call_args.kwargs["fields"] == {"parent": None}
        assert call_args.kwargs["parent"].key == "TEST-2"

    async def test_create_forwards_fields_untouched(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
    ) -> None:
        mock_issues_protocol.issue_create.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_create",
            {
                "queue": "TEST",
                "summary": "Summary",
                "fields": {"assignee": "jdoe", "storyPoints": 3},
            },
        )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_create.call_args
        assert call_args.kwargs["fields"] == {"assignee": "jdoe", "storyPoints": 3}


class TestCreateUpdateSymmetry:
    """A value accepted by issue_create must be accepted by issue_update: the
    API takes a bare key or id on both, and an agent that creates an issue with
    a scalar then updates it the same way used to hit a schema error."""

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("type", "bug"),
            ("type", 2),
            ("priority", "critical"),
            ("priority", 4),
            ("parent", "TEST-2"),
        ],
        ids=["type-key", "type-id", "priority-key", "priority-id", "parent-key"],
    )
    async def test_update_takes_the_same_bare_values_as_create(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_issue: Issue,
        field: str,
        value: str | int,
    ) -> None:
        mock_issues_protocol.issue_update.return_value = sample_issue

        result = await client_session.call_tool(
            "issue_update", {"issue_id": "TEST-1", field: value}
        )

        assert not result.is_error
        assert mock_issues_protocol.issue_update.call_args.kwargs[field] == value


class TestIssueAddChecklistItems:
    async def test_adds_items(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_checklist: list[ChecklistItem],
    ) -> None:
        mock_issues_protocol.issue_add_checklist_items.return_value = sample_checklist

        result = await client_session.call_tool(
            "issue_add_checklist_items",
            {
                "issue_id": "TEST-123",
                "items": [
                    {"text": "Complete the implementation"},
                    {"text": "Write unit tests", "checked": True},
                ],
            },
        )

        assert not result.is_error
        mock_issues_protocol.issue_add_checklist_items.assert_called_once()
        call_args = mock_issues_protocol.issue_add_checklist_items.call_args
        assert call_args.args[0] == "TEST-123"
        items = call_args.kwargs["items"]
        assert [item.text for item in items] == [
            "Complete the implementation",
            "Write unit tests",
        ]
        assert items[1].checked is True
        content = get_tool_result_content(result)
        assert isinstance(content, list)
        assert content[0]["id"] == sample_checklist[0].id

    async def test_empty_items_raises_error(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session.call_tool(
            "issue_add_checklist_items",
            {"issue_id": "TEST-123", "items": []},
        )

        assert result.is_error
        mock_issues_protocol.issue_add_checklist_items.assert_not_called()

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_add_checklist_items",
            {"issue_id": "RESTRICTED-123", "items": [{"text": "Do the thing"}]},
        )

        assert result.is_error
        mock_issues_protocol.issue_add_checklist_items.assert_not_called()


class TestIssueUpdateChecklistItem:
    async def test_updates_item(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_checklist: list[ChecklistItem],
    ) -> None:
        mock_issues_protocol.issue_update_checklist_item.return_value = sample_checklist

        result = await client_session.call_tool(
            "issue_update_checklist_item",
            {
                "issue_id": "TEST-123",
                "checklist_item_id": "checklist-1",
                "checked": True,
                "deadline": {"date": "2026-08-20T00:00:00"},
            },
        )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_update_checklist_item.call_args
        assert call_args.args == ("TEST-123", "checklist-1")
        assert call_args.kwargs["checked"] is True
        assert call_args.kwargs["text"] is None
        assert call_args.kwargs["deadline"].deadline_type == "date"

    async def test_omitted_parameters_are_passed_as_none(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_checklist: list[ChecklistItem],
    ) -> None:
        mock_issues_protocol.issue_update_checklist_item.return_value = sample_checklist

        result = await client_session.call_tool(
            "issue_update_checklist_item",
            {
                "issue_id": "TEST-123",
                "checklist_item_id": "checklist-1",
                "text": "New text",
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update_checklist_item.call_args.kwargs
        assert call_kwargs["text"] == "New text"
        assert call_kwargs["checked"] is None
        assert call_kwargs["assignee"] is None
        assert call_kwargs["deadline"] is None
        assert call_kwargs["clear_assignee"] is False
        assert call_kwargs["clear_deadline"] is False

    async def test_clear_flags_are_passed_through(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_checklist: list[ChecklistItem],
    ) -> None:
        mock_issues_protocol.issue_update_checklist_item.return_value = sample_checklist

        result = await client_session.call_tool(
            "issue_update_checklist_item",
            {
                "issue_id": "TEST-123",
                "checklist_item_id": "checklist-1",
                "clear_assignee": True,
                "clear_deadline": True,
            },
        )

        assert not result.is_error
        call_kwargs = mock_issues_protocol.issue_update_checklist_item.call_args.kwargs
        assert call_kwargs["clear_assignee"] is True
        assert call_kwargs["clear_deadline"] is True
        assert call_kwargs["assignee"] is None
        assert call_kwargs["deadline"] is None

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_update_checklist_item",
            {
                "issue_id": "RESTRICTED-123",
                "checklist_item_id": "checklist-1",
                "checked": True,
            },
        )

        assert result.is_error
        mock_issues_protocol.issue_update_checklist_item.assert_not_called()


class TestIssueDeleteChecklistItem:
    async def test_deletes_item(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        mock_issues_protocol.issue_delete_checklist_item.return_value = []

        result = await client_session.call_tool(
            "issue_delete_checklist_item",
            {"issue_id": "TEST-123", "checklist_item_id": "checklist-1"},
        )

        assert not result.is_error
        call_args = mock_issues_protocol.issue_delete_checklist_item.call_args
        assert call_args.args == ("TEST-123", "checklist-1")

    async def test_restricted_queue_raises_error(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_limits.call_tool(
            "issue_delete_checklist_item",
            {"issue_id": "RESTRICTED-123", "checklist_item_id": "checklist-1"},
        )

        assert result.is_error
        mock_issues_protocol.issue_delete_checklist_item.assert_not_called()


class TestIssueAddAttachment:
    @pytest.fixture
    def upload_file(self, upload_root: Path) -> Path:
        path = upload_root / "reports" / "screenshot.png"
        path.parent.mkdir()
        path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")
        return path

    @pytest.mark.parametrize(
        ("options", "expected_filename"),
        [({}, "screenshot.png"), ({"filename": "Ошибка.png"}, "Ошибка.png")],
    )
    async def test_streams_a_relative_file(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        sample_attachment: IssueAttachment,
        upload_file: Path,
        monkeypatch: pytest.MonkeyPatch,
        options: dict[str, str],
        expected_filename: str,
    ) -> None:
        expected = upload_file.read_bytes()
        monkeypatch.setattr(_attachment_file, "CHUNK_SIZE", 4)

        async def receive(
            issue_id: str,
            *,
            content: AsyncIterable[bytes],
            filename: str,
            auth: YandexAuth,
        ) -> IssueAttachment:
            assert issue_id == "TEST-123"
            assert filename == expected_filename
            assert [chunk async for chunk in content] == [
                expected[:4],
                expected[4:8],
                expected[8:],
            ]
            return sample_attachment

        mock_issues_protocol.issue_add_attachment.side_effect = receive
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": "reports/screenshot.png", **options},
        )

        assert not result.is_error
        mock_issues_protocol.issue_add_attachment.assert_awaited_once()
        assert get_tool_result_content(result)["id"] == sample_attachment.id

    @pytest.mark.parametrize(
        "file_path",
        [
            "",
            ".",
            "../screenshot.png",
            "reports/../screenshot.png",
            r"reports\..\screenshot.png",
            "/outside/file.png",
            r"C:\outside\file.png",
            r"C:file.png",
            r"\outside\file.png",
            r"\\host\share\file.png",
            "reports/file.png:stream",
            "reports/file\x00.png",
        ],
    )
    async def test_rejects_unsafe_paths_without_opening(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_root: Path,
        file_path: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        opener = Mock()
        monkeypatch.setattr(_attachment_file, "open_async_file", opener)
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": file_path},
        )
        assert "relative file path" in error_text(result)
        assert str(upload_root) not in error_text(result)
        opener.assert_not_called()
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    async def test_rejects_absolute_path_even_inside_upload_root(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_file: Path,
        upload_root: Path,
    ) -> None:
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": str(upload_file)},
        )
        assert "relative file path" in error_text(result)
        assert str(upload_root) not in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    @pytest.mark.parametrize("directory_link", [False, True])
    async def test_symlinks_cannot_escape_the_root(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_root: Path,
        directory_link: bool,
    ) -> None:
        outside = upload_root.parent / "outside"
        outside.mkdir()
        secret = outside / "secret.txt"
        secret.write_text("secret", encoding="utf-8")
        link = upload_root / "link"
        try:
            link.symlink_to(
                outside if directory_link else secret,
                target_is_directory=directory_link,
            )
        except OSError:
            pytest.skip("Symlinks are unavailable on this host")
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {
                "issue_id": "TEST-123",
                "file_path": "link/secret.txt" if directory_link else "link",
            },
        )
        assert "Could not open" in error_text(result)
        assert str(upload_root) not in error_text(result)
        assert str(outside) not in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    async def test_hard_link_cannot_expose_an_external_file(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_root: Path,
    ) -> None:
        outside = upload_root.parent / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        try:
            (upload_root / "link.txt").hardlink_to(outside)
        except OSError:
            pytest.skip("Hard links are unavailable on this host")
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": "link.txt"},
        )
        assert "regular file" in error_text(result)
        assert str(upload_root) not in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    @pytest.mark.parametrize("file_path", ["missing.png", "reports"])
    async def test_unavailable_files_do_not_reveal_the_root(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_file: Path,
        upload_root: Path,
        file_path: str,
    ) -> None:
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": file_path},
        )
        assert "Could not open" in error_text(result)
        assert str(upload_root) not in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    async def test_size_limit_checked_before_starting_upload(
        self,
        client_session: Client,
        mock_issues_protocol: AsyncMock,
        upload_file: Path,
        upload_root: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(_attachment_file, "MAX_ATTACHMENT_SIZE", 4)
        result = await client_session.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "TEST-123", "file_path": "reports/screenshot.png"},
        )
        assert "upload limit" in error_text(result)
        assert str(upload_root) not in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    @pytest.mark.parametrize(
        ("issue_id", "message"),
        [
            ("RESTRICTED-123", "RESTRICTED-123"),
            ("ALLOWED-1/../RESTRICTED-123", "Pass an issue key"),
            ("ALLOWED-1%2F..%2FRESTRICTED-123", "Pass an issue key"),
        ],
    )
    async def test_restricted_or_invalid_keys_fail_before_opening(
        self,
        client_session_with_limits: Client,
        mock_issues_protocol: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
        issue_id: str,
        message: str,
    ) -> None:
        opener = Mock()
        monkeypatch.setattr(_attachment_file, "open_async_file", opener)
        result = await client_session_with_limits.call_tool(
            "issue_add_attachment_local",
            {"issue_id": issue_id, "file_path": "reports/screenshot.png"},
        )
        assert message in error_text(result)
        opener.assert_not_called()
        mock_issues_protocol.issue_add_attachment.assert_not_called()

    async def test_read_only_queue_raises_error(
        self,
        client_session_with_read_only_queues: Client,
        mock_issues_protocol: AsyncMock,
    ) -> None:
        result = await client_session_with_read_only_queues.call_tool(
            "issue_add_attachment_local",
            {"issue_id": "READONLY-1", "file_path": "reports/screenshot.png"},
        )
        assert "read-only" in error_text(result)
        mock_issues_protocol.issue_add_attachment.assert_not_called()
