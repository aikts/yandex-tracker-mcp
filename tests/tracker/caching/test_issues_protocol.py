from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock

import pytest

from mcp_tracker.tracker.caching.client import make_cached_protocols
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.inputs import ChecklistItemInput
from mcp_tracker.tracker.proto.types.issues import (
    ChangelogEntry,
    ChangelogPage,
    ChecklistItem,
    CommentsPage,
    Issue,
    IssueAttachment,
    IssueAttachmentReference,
    IssueComment,
    IssueLink,
    IssueTransition,
    Worklog,
)
from mcp_tracker.tracker.proto.types.refs import IssueReference


async def attachment_chunks() -> AsyncIterator[bytes]:
    yield b"data"


class TestCachingIssuesProtocol:
    @pytest.fixture
    def mock_original(self) -> AsyncMock:
        original = AsyncMock()
        original.issue_get.return_value = Issue(key="TEST-1", summary="Test Issue")
        original.issues_get_links.return_value = [
            IssueLink(
                id=1,
                object=IssueReference(
                    id="TEST-2", key="TEST-2", display="Linked Issue"
                ),
            )
        ]
        original.issue_get_comments.return_value = CommentsPage(
            comments=[IssueComment(id=1, text="Test comment")]
        )
        original.issues_find.return_value = [Issue(key="TEST-1", summary="Test Issue")]
        original.issue_get_worklogs.return_value = [Worklog(id=1)]
        original.issue_get_attachments.return_value = [
            IssueAttachment(id="att-1", name="test.txt")
        ]
        original.issues_count.return_value = 42
        original.issue_get_checklist.return_value = [
            ChecklistItem(id="item-1", text="Test item")
        ]
        original.issue_get_transitions.return_value = [
            IssueTransition(id="close", display="Close")
        ]
        original.issue_get_changelog.return_value = ChangelogPage(
            entries=[ChangelogEntry(id="changelog-1", type="IssueWorkflow")],
            next_cursor=None,
        )
        original.issue_create.return_value = Issue(key="TEST-2", summary="New Issue")
        original.issue_execute_transition.return_value = [
            IssueTransition(id="reopen", display="Reopen")
        ]
        original.issue_close.return_value = [
            IssueTransition(id="reopen", display="Reopen")
        ]
        original.issue_update.return_value = Issue(
            key="TEST-1", summary="Updated Issue"
        )
        original.issue_move.return_value = Issue(
            key="NEWQUEUE-42", summary="Moved Issue"
        )
        original.issue_add_link.return_value = IssueLink(
            id=2,
            object=IssueReference(id="TEST-2", key="TEST-2", display="Linked Issue"),
        )
        return original

    @pytest.fixture
    def caching_issues_protocol(self, mock_original: AsyncMock) -> Any:
        cache_config = {"ttl": 300}
        cache_collection = make_cached_protocols(cache_config)
        return cache_collection.issues(mock_original)

    async def test_issue_get_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_get("TEST-1", auth=yandex_auth)

        mock_original.issue_get.assert_called_once_with("TEST-1", auth=yandex_auth)
        assert result == mock_original.issue_get.return_value

    async def test_issues_get_links_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issues_get_links("TEST-1")

        mock_original.issues_get_links.assert_called_once_with("TEST-1", auth=None)
        assert result == mock_original.issues_get_links.return_value

    async def test_issue_get_comments_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_get_comments("TEST-1")

        mock_original.issue_get_comments.assert_called_once_with(
            "TEST-1", per_page=50, cursor=None, auth=None
        )
        assert result == mock_original.issue_get_comments.return_value

    async def test_issue_add_link_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_add_link(
            "TEST-1", relationship="relates", issue="TEST-2"
        )

        mock_original.issue_add_link.assert_called_once_with(
            "TEST-1", relationship="relates", issue="TEST-2", auth=None
        )
        assert result == mock_original.issue_add_link.return_value

    async def test_issue_delete_link_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_delete_link("TEST-1", 10)

        mock_original.issue_delete_link.assert_called_once_with("TEST-1", 10, auth=None)
        assert result == mock_original.issue_delete_link.return_value

    async def test_issues_find_calls_original_with_all_params(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issues_find(
            "query", per_page=20, page=3, fields=["key"], auth=yandex_auth
        )

        mock_original.issues_find.assert_called_once_with(
            query="query", per_page=20, page=3, fields=["key"], auth=yandex_auth
        )
        assert result == mock_original.issues_find.return_value

    async def test_issue_get_worklogs_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_get_worklogs("TEST-1")

        mock_original.issue_get_worklogs.assert_called_once_with("TEST-1", auth=None)
        assert result == mock_original.issue_get_worklogs.return_value

    async def test_comments_include_new_attachments_immediately(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        before = IssueComment.model_construct(id=10, text="Existing comment")
        after = IssueComment.model_construct(
            id=10,
            text=before.text,
            attachments=[IssueAttachmentReference.model_construct(id="17")],
        )
        mock_original.issue_get_comments.side_effect = [
            CommentsPage(comments=[before]),
            CommentsPage(comments=[after]),
        ]
        mock_original.issue_update_comment.return_value = after

        assert (
            await caching_issues_protocol.issue_get_comments("TEST-1")
        ).comments == [before]
        await caching_issues_protocol.issue_update_comment(
            "TEST-1", 10, text="Existing comment", attachment_ids=["4159"]
        )
        assert (
            await caching_issues_protocol.issue_get_comments("TEST-1")
        ).comments == [after]
        assert mock_original.issue_update_comment.call_args.kwargs[
            "attachment_ids"
        ] == ["4159"]

    async def test_issue_delete_attachment_forwards_auth(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        await caching_issues_protocol.issue_delete_attachment(
            "TEST-1", "17", auth=yandex_auth
        )
        mock_original.issue_delete_attachment.assert_awaited_once_with(
            "TEST-1", "17", auth=yandex_auth
        )

    async def test_issue_get_attachments_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_get_attachments("TEST-1")

        mock_original.issue_get_attachments.assert_called_once_with("TEST-1", auth=None)
        assert result == mock_original.issue_get_attachments.return_value

    async def test_issue_add_attachment_is_a_passthrough(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        new_attachment = IssueAttachment.model_construct(id="att-1", name="a.png")
        second_attachment = IssueAttachment.model_construct(id="att-2", name="a.png")
        mock_original.issue_add_attachment.side_effect = [
            new_attachment,
            second_attachment,
        ]
        mock_original.issue_get_attachments.side_effect = [[], [new_attachment]]
        assert await caching_issues_protocol.issue_get_attachments("TEST-1") == []

        first_stream = attachment_chunks()
        first = await caching_issues_protocol.issue_add_attachment(
            "TEST-1", content=first_stream, filename="a.png", auth=yandex_auth
        )
        assert await caching_issues_protocol.issue_get_attachments("TEST-1") == [
            new_attachment
        ]

        second_stream = attachment_chunks()
        second = await caching_issues_protocol.issue_add_attachment(
            "TEST-1", content=second_stream, filename="a.png", auth=yandex_auth
        )

        assert mock_original.issue_add_attachment.await_count == 2
        mock_original.issue_add_attachment.assert_awaited_with(
            "TEST-1", content=second_stream, filename="a.png", auth=yandex_auth
        )
        assert (first.id, second.id) == ("att-1", "att-2")

    async def test_issues_count_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issues_count(
            "test query", auth=yandex_auth
        )

        mock_original.issues_count.assert_called_once_with(
            "test query", auth=yandex_auth
        )
        assert result == mock_original.issues_count.return_value

    async def test_issue_get_checklist_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_get_checklist("TEST-1")

        mock_original.issue_get_checklist.assert_called_once_with("TEST-1", auth=None)
        assert result == mock_original.issue_get_checklist.return_value

    async def test_issue_add_checklist_items_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        items = [ChecklistItemInput(text="Test item")]

        result = await caching_issues_protocol.issue_add_checklist_items(
            "TEST-1", items=items, auth=yandex_auth
        )

        mock_original.issue_add_checklist_items.assert_called_once_with(
            "TEST-1", items=items, auth=yandex_auth
        )
        assert result == mock_original.issue_add_checklist_items.return_value

    async def test_issue_update_checklist_item_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_update_checklist_item(
            "TEST-1", "item-1", checked=True
        )

        mock_original.issue_update_checklist_item.assert_called_once_with(
            "TEST-1",
            "item-1",
            text=None,
            checked=True,
            assignee=None,
            deadline=None,
            clear_assignee=False,
            clear_deadline=False,
            auth=None,
        )
        assert result == mock_original.issue_update_checklist_item.return_value

    async def test_issue_delete_checklist_item_calls_original(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_delete_checklist_item(
            "TEST-1", "item-1"
        )

        mock_original.issue_delete_checklist_item.assert_called_once_with(
            "TEST-1", "item-1", auth=None
        )
        assert result == mock_original.issue_delete_checklist_item.return_value

    async def test_issue_get_transitions_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_get_transitions(
            "TEST-1", auth=yandex_auth
        )

        mock_original.issue_get_transitions.assert_called_once_with(
            "TEST-1", auth=yandex_auth
        )
        assert result == mock_original.issue_get_transitions.return_value

    async def test_issue_get_transitions_calls_original_without_auth(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_get_transitions("TEST-1")

        mock_original.issue_get_transitions.assert_called_once_with("TEST-1", auth=None)
        assert result == mock_original.issue_get_transitions.return_value

    async def test_issue_get_changelog_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_get_changelog(
            "TEST-1",
            per_page=10,
            cursor="prev-id",
            field="status",
            type="IssueWorkflow",
            auth=yandex_auth,
        )

        mock_original.issue_get_changelog.assert_called_once_with(
            "TEST-1",
            per_page=10,
            cursor="prev-id",
            field="status",
            type="IssueWorkflow",
            auth=yandex_auth,
        )
        assert result == mock_original.issue_get_changelog.return_value

    async def test_issue_create_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_create(
            "TEST",
            "New Issue",
            type=1,
            description="Test description",
            assignee="user1",
            priority="high",
            parent="TEST-1",
            sprint=["sprint-1"],
            auth=yandex_auth,
        )

        mock_original.issue_create.assert_called_once_with(
            "TEST",
            "New Issue",
            type=1,
            description="Test description",
            markup_type=None,
            assignee="user1",
            priority="high",
            parent="TEST-1",
            sprint=["sprint-1"],
            followers=None,
            components=None,
            tags=None,
            deadline=None,
            project=None,
            attachment_ids=None,
            fields=None,
            auth=yandex_auth,
        )
        assert result == mock_original.issue_create.return_value

    async def test_issue_create_calls_original_with_minimal_params(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_create("TEST", "New Issue")

        mock_original.issue_create.assert_called_once_with(
            "TEST",
            "New Issue",
            type=None,
            description=None,
            markup_type=None,
            assignee=None,
            priority=None,
            parent=None,
            sprint=None,
            followers=None,
            components=None,
            tags=None,
            deadline=None,
            project=None,
            attachment_ids=None,
            fields=None,
            auth=None,
        )
        assert result == mock_original.issue_create.return_value

    async def test_issue_execute_transition_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_execute_transition(
            "TEST-1",
            "close",
            comment="Closing issue",
            fields={"resolution": "fixed"},
            on_behalf_of=42,
            auth=yandex_auth,
        )

        mock_original.issue_execute_transition.assert_called_once_with(
            "TEST-1",
            "close",
            comment="Closing issue",
            fields={"resolution": "fixed"},
            on_behalf_of=42,
            auth=yandex_auth,
        )
        assert result == mock_original.issue_execute_transition.return_value

    async def test_issue_execute_transition_calls_original_with_minimal_params(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_execute_transition(
            "TEST-1", "close"
        )

        mock_original.issue_execute_transition.assert_called_once_with(
            "TEST-1",
            "close",
            comment=None,
            fields=None,
            on_behalf_of=None,
            auth=None,
        )
        assert result == mock_original.issue_execute_transition.return_value

    async def test_issue_close_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_close(
            "TEST-1",
            "fixed",
            comment="Done",
            fields={"version": "1.0"},
            on_behalf_of=42,
            auth=yandex_auth,
        )

        mock_original.issue_close.assert_called_once_with(
            "TEST-1",
            "fixed",
            comment="Done",
            fields={"version": "1.0"},
            on_behalf_of=42,
            auth=yandex_auth,
        )
        assert result == mock_original.issue_close.return_value

    async def test_issue_close_calls_original_with_minimal_params(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_close("TEST-1", "fixed")

        mock_original.issue_close.assert_called_once_with(
            "TEST-1",
            "fixed",
            comment=None,
            fields=None,
            on_behalf_of=None,
            auth=None,
        )
        assert result == mock_original.issue_close.return_value

    async def test_issue_update_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_update(
            "TEST-1",
            summary="Updated Summary",
            description="Updated description",
            tags=["tag1", "tag2"],
            auth=yandex_auth,
        )

        mock_original.issue_update.assert_called_once_with(
            "TEST-1",
            summary="Updated Summary",
            description="Updated description",
            markup_type=None,
            parent=None,
            sprint=None,
            type=None,
            priority=None,
            assignee=None,
            followers=None,
            components=None,
            project=None,
            attachment_ids=None,
            description_attachment_ids=None,
            tags=["tag1", "tag2"],
            deadline=None,
            version=None,
            fields=None,
            auth=yandex_auth,
        )
        assert result == mock_original.issue_update.return_value

    async def test_issue_update_calls_original_with_minimal_params(
        self, caching_issues_protocol: Any, mock_original: AsyncMock
    ) -> None:
        result = await caching_issues_protocol.issue_update("TEST-1")

        mock_original.issue_update.assert_called_once_with(
            "TEST-1",
            summary=None,
            description=None,
            markup_type=None,
            parent=None,
            sprint=None,
            type=None,
            priority=None,
            assignee=None,
            followers=None,
            components=None,
            project=None,
            attachment_ids=None,
            description_attachment_ids=None,
            tags=None,
            deadline=None,
            version=None,
            fields=None,
            auth=None,
        )
        assert result == mock_original.issue_update.return_value
        assert result == mock_original.issue_update.return_value

    async def test_issue_move_calls_original(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        result = await caching_issues_protocol.issue_move(
            "TEST-1", "NEWQUEUE", auth=yandex_auth
        )

        mock_original.issue_move.assert_called_once_with(
            "TEST-1",
            "NEWQUEUE",
            notify=True,
            notify_author=False,
            move_all_fields=False,
            initial_status=False,
            auth=yandex_auth,
        )
        assert result == mock_original.issue_move.return_value

    async def test_issue_move_forwards_optional_flags(
        self,
        caching_issues_protocol: Any,
        mock_original: AsyncMock,
        yandex_auth: YandexAuth,
    ) -> None:
        await caching_issues_protocol.issue_move(
            "TEST-1",
            "NEWQUEUE",
            notify=False,
            notify_author=True,
            move_all_fields=True,
            initial_status=True,
            auth=yandex_auth,
        )

        mock_original.issue_move.assert_called_once_with(
            "TEST-1",
            "NEWQUEUE",
            notify=False,
            notify_author=True,
            move_all_fields=True,
            initial_status=True,
            auth=yandex_auth,
        )
