from typing import Any
from unittest.mock import AsyncMock

import pytest

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.issues import IssueComment
from mcp_tracker.tracker.proto.types.users import User
from tests.mcp.conftest import call_tool_over_http, create_test_settings

HEADER = "X-Forwarded-Email"
JANE = User.model_construct(uid=42, login="jdoe@example.com", display="Jane Doe")


def add_comment(
    app_context: AppContext,
    text: str,
    *,
    signature_enabled: bool = True,
    headers: dict[str, str] | None = None,
) -> None:
    result = call_tool_over_http(
        app_context,
        create_test_settings(
            user_header=HEADER, comment_signature_enabled=signature_enabled
        ),
        "issue_add_comment",
        {"issue_id": "TEST-1", "text": text},
        {HEADER: "jdoe@example.com"} if headers is None else headers,
    )
    assert not result.isError


@pytest.fixture(autouse=True)
def tracker_answers(
    mock_users_protocol: AsyncMock,
    mock_issues_protocol: AsyncMock,
    sample_comment: IssueComment,
) -> None:
    mock_users_protocol.user_get.return_value = JANE
    mock_issues_protocol.issue_add_comment.return_value = sample_comment


ISSUE = {"issue_id": "TEST-1"}
ENTITY = {"entity_id": "abc123"}


@pytest.mark.parametrize(
    ("tool", "target", "parameter"),
    [
        ("issue_add_comment", ISSUE, "text"),
        ("issue_update_comment", {**ISSUE, "comment_id": 1}, "text"),
        ("issue_execute_transition", {**ISSUE, "transition_id": "close"}, "comment"),
        ("issue_close", {**ISSUE, "resolution_id": "fixed"}, "comment"),
        ("project_add_comment", ENTITY, "text"),
        ("project_update_comment", {**ENTITY, "comment_id": 1}, "text"),
        ("project_update", ENTITY, "comment"),
        ("portfolio_add_comment", ENTITY, "text"),
        ("portfolio_update_comment", {**ENTITY, "comment_id": 1}, "text"),
        ("portfolio_update", ENTITY, "comment"),
        ("goal_add_comment", ENTITY, "text"),
        ("goal_update_comment", {**ENTITY, "comment_id": 1}, "text"),
        ("goal_update", ENTITY, "comment"),
    ],
)
def test_every_comment_starts_with_the_name_of_the_user_from_the_header(
    mock_app_context: AppContext,
    mock_users_protocol: AsyncMock,
    tool: str,
    target: dict[str, Any],
    parameter: str,
) -> None:
    protocol = (
        mock_app_context.issues
        if tool.startswith("issue_")
        else mock_app_context.entities
    )

    call_tool_over_http(
        mock_app_context,
        create_test_settings(user_header=HEADER, comment_signature_enabled=True),
        tool,
        {**target, parameter: "Ready for review"},
        {HEADER: "jdoe@example.com"},
    )

    mock_users_protocol.user_get.assert_awaited_once_with(
        "jdoe@example.com", auth=YandexAuth()
    )
    assert (
        getattr(protocol, tool).call_args.kwargs[parameter]
        == "**Jane Doe:**\n\nReady for review"
    )


@pytest.mark.parametrize(
    ("signature_enabled", "headers"),
    [
        (False, {HEADER: "jdoe@example.com"}),
        (True, {}),
        (True, {HEADER: " "}),
    ],
    ids=["signature-off", "header-absent", "header-blank"],
)
def test_comment_stays_as_written_without_the_signature_or_the_header(
    mock_app_context: AppContext,
    mock_issues_protocol: AsyncMock,
    signature_enabled: bool,
    headers: dict[str, str],
) -> None:
    add_comment(
        mock_app_context,
        "Ready for review",
        signature_enabled=signature_enabled,
        headers=headers,
    )

    assert (
        mock_issues_protocol.issue_add_comment.call_args.kwargs["text"]
        == "Ready for review"
    )


def test_comment_written_with_the_users_own_token_is_not_signed(
    mock_app_context: AppContext, mock_issues_protocol: AsyncMock
) -> None:
    add_comment(
        mock_app_context,
        "Ready for review",
        headers={HEADER: "jdoe@example.com", "Authorization": "Bearer jane-token"},
    )

    sent = mock_issues_protocol.issue_add_comment.call_args.kwargs
    assert sent["auth"] == YandexAuth(token="jane-token")
    assert sent["text"] == "Ready for review"


def test_text_that_already_carries_the_signature_is_not_signed_twice(
    mock_app_context: AppContext, mock_issues_protocol: AsyncMock
) -> None:
    add_comment(mock_app_context, "**Jane Doe:**\n\nReady for release")

    assert (
        mock_issues_protocol.issue_add_comment.call_args.kwargs["text"]
        == "**Jane Doe:**\n\nReady for release"
    )


@pytest.mark.parametrize(
    "user",
    [None, User.model_construct(uid=42, login="jdoe@example.com", display=None)],
    ids=["unknown-to-tracker", "no-display-name"],
)
def test_user_without_a_name_in_tracker_is_signed_with_the_header_value(
    mock_app_context: AppContext,
    mock_users_protocol: AsyncMock,
    mock_issues_protocol: AsyncMock,
    user: User | None,
) -> None:
    mock_users_protocol.user_get.return_value = user

    add_comment(mock_app_context, "Ready for review")

    assert (
        mock_issues_protocol.issue_add_comment.call_args.kwargs["text"]
        == "**jdoe@example.com:**\n\nReady for review"
    )


@pytest.mark.parametrize("tool", ["issue_execute_transition", "issue_close"])
def test_closing_without_a_comment_adds_no_signature(
    mock_app_context: AppContext, mock_issues_protocol: AsyncMock, tool: str
) -> None:
    call_tool_over_http(
        mock_app_context,
        create_test_settings(user_header=HEADER, comment_signature_enabled=True),
        tool,
        {**ISSUE, "transition_id": "close", "resolution_id": "fixed"},
        {HEADER: "jdoe@example.com"},
    )

    assert getattr(mock_issues_protocol, tool).call_args.kwargs["comment"] is None
