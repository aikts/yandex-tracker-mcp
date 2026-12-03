from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp.client.session import ClientSession
from mcp.types import TextContent

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.server import create_mcp_server
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.attachments import Attachment, AttachmentDownload
from mcp_tracker.tracker.proto.types.entities import EntityType
from mcp_tracker.tracker.proto.types.issues import IssueComment
from tests.mcp.conftest import (
    create_test_settings,
    get_tool_result_content,
    make_test_lifespan,
    safe_client_session,
)

KINDS = ["goal", "project", "portfolio"]


@pytest.mark.parametrize("kind", KINDS)
async def test_entity_attachment_local_round_trip(
    client_session: ClientSession,
    mock_entities_protocol: AsyncMock,
    upload_root: Path,
    kind: EntityType,
) -> None:
    data = b"fixture"
    attachment = Attachment.model_construct(id="17", name="fixture.txt")
    (upload_root / "fixture.txt").write_bytes(data)

    async def upload(
        entity_type: EntityType,
        entity_id: str,
        *,
        content: AsyncIterable[bytes],
        filename: str,
        notify: bool | None,
        auth: YandexAuth,
    ) -> list[Attachment]:
        assert (entity_type, entity_id, filename, notify, auth) == (
            kind,
            "42",
            "fixture.txt",
            False,
            YandexAuth(),
        )
        assert b"".join([chunk async for chunk in content]) == data
        return [attachment]

    mock_entities_protocol.entity_add_attachment.side_effect = upload
    mock_entities_protocol.entity_get_attachments.return_value = [attachment]

    async def chunks() -> AsyncIterator[bytes]:
        yield data

    @asynccontextmanager
    async def open_download(
        entity_type: EntityType,
        entity_id: str,
        attachment_id: str,
        *,
        max_bytes: int,
        auth: YandexAuth,
        timeout: float | None = None,
    ) -> AsyncIterator[AttachmentDownload]:
        assert (entity_type, entity_id, attachment_id, auth) == (
            kind,
            "42",
            "17",
            YandexAuth(),
        )
        assert (max_bytes, timeout) in {(1024**2, None), (128 * 1024**2, 300.0)}
        yield AttachmentDownload(attachment, "text/plain", None, chunks())

    mock_entities_protocol.entity_open_attachment.side_effect = open_download
    added = await client_session.call_tool(
        "entity_add_attachment_local",
        {
            "entity_type": kind,
            "entity_id": "42",
            "file_path": "fixture.txt",
            "notify": False,
        },
    )
    assert not added.isError
    (added_file,) = get_tool_result_content(added)
    assert added_file["id"] == "17"

    listed = await client_session.call_tool(
        "entity_get_attachments", {"entity_type": kind, "entity_id": "42"}
    )
    assert not listed.isError
    (listed_file,) = get_tool_result_content(listed)
    assert listed_file["id"] == "17"

    args = {"entity_type": kind, "entity_id": "42", "attachment_id": "17"}
    inline = await client_session.call_tool("entity_get_attachments", args)
    assert not inline.isError and inline.structuredContent is None
    assert isinstance(inline.content[1], TextContent)
    assert inline.content[1].text == "fixture"

    saved = await client_session.call_tool(
        "entity_get_attachments", {**args, "save_to_disk": True}
    )
    assert not saved.isError
    file_path = Path(get_tool_result_content(saved)["file_path"])
    assert not file_path.is_absolute()
    assert (upload_root / file_path).read_bytes() == data


@pytest.mark.parametrize("kind", KINDS)
async def test_temporary_entity_file_can_be_attached_to_a_comment(
    client_session: ClientSession,
    mock_entities_protocol: AsyncMock,
    mock_attachments_protocol: AsyncMock,
    upload_root: Path,
    kind: EntityType,
) -> None:
    (upload_root / "fixture.txt").write_bytes(b"fixture")
    mock_attachments_protocol.upload_temporary_attachment.return_value = (
        Attachment.model_construct(id="4159", name="fixture.txt")
    )
    write = getattr(mock_entities_protocol, f"{kind}_add_comment")
    write.return_value = IssueComment.model_construct(id=10)

    staged = await client_session.call_tool(
        "attachment_add_temporary_local",
        {"file_path": "fixture.txt"},
    )
    assert not staged.isError
    assert (
        mock_attachments_protocol.upload_temporary_attachment.call_args.kwargs[
            "filename"
        ]
        == "fixture.txt"
    )
    result = await client_session.call_tool(
        f"{kind}_add_comment",
        {
            "entity_id": "42",
            "text": "Attachment",
            "attachment_ids": [get_tool_result_content(staged)["id"]],
        },
    )
    assert not result.isError
    assert write.call_args.kwargs["attachment_ids"] == ["4159"]


@pytest.mark.parametrize(
    ("read_only", "download_enabled", "transport"),
    [(True, True, "stdio"), (False, False, "stdio"), (False, False, "streamable-http")],
)
async def test_entity_get_attachments_checks_disk_permission_before_opening_stream(
    mock_app_context: AppContext,
    mock_entities_protocol: AsyncMock,
    read_only: bool,
    download_enabled: bool,
    transport: str,
) -> None:
    settings = create_test_settings(
        read_only=read_only, attachment_download_enabled=download_enabled
    ).model_copy(update={"transport": transport})
    server = create_mcp_server(settings, lifespan=make_test_lifespan(mock_app_context))
    mock_entities_protocol.entity_get_attachments.return_value = []
    async with safe_client_session(server) as session:
        tools = await session.list_tools()
        retrieval = next(
            tool for tool in tools.tools if tool.name == "entity_get_attachments"
        )
        assert retrieval.annotations is not None
        assert retrieval.annotations.readOnlyHint is True

        args = {"entity_type": "goal", "entity_id": "42"}
        listed = await session.call_tool("entity_get_attachments", args)
        assert not listed.isError
        blocked = await session.call_tool(
            "entity_get_attachments",
            {**args, "attachment_id": "17", "save_to_disk": True},
        )
        assert blocked.isError
        mock_entities_protocol.entity_open_attachment.assert_not_called()


async def test_entity_tool_requires_known_type_and_id_for_disk_saving(
    client_session: ClientSession, mock_entities_protocol: AsyncMock
) -> None:
    bad_type = await client_session.call_tool(
        "entity_get_attachments", {"entity_type": "issue", "entity_id": "42"}
    )
    missing_id = await client_session.call_tool(
        "entity_get_attachments",
        {"entity_type": "goal", "entity_id": "42", "save_to_disk": True},
    )
    assert bad_type.isError and missing_id.isError
    mock_entities_protocol.entity_get_attachments.assert_not_called()
    mock_entities_protocol.entity_open_attachment.assert_not_called()


@pytest.mark.parametrize(
    "tool_name",
    [
        "entity_get_attachments",
        "entity_add_attachment_local",
        "entity_delete_attachment",
    ],
)
async def test_entity_attachment_tool_describes_each_entity_type(
    client_session: ClientSession, tool_name: str
) -> None:
    tools = await client_session.list_tools()
    tool = next(tool for tool in tools.tools if tool.name == tool_name)
    assert tool.description is not None
    assert "project (проект)" in tool.description
    assert "portfolio (портфель)" in tool.description
    assert "goal (цель)" in tool.description
    assert set(tool.inputSchema["properties"]["entity_type"]["enum"]) == set(KINDS)


@pytest.mark.parametrize("kind", KINDS)
async def test_delete_entity_attachment(
    client_session: ClientSession, mock_entities_protocol: AsyncMock, kind: EntityType
) -> None:
    result = await client_session.call_tool(
        "entity_delete_attachment",
        {"entity_type": kind, "entity_id": "42", "attachment_id": "17"},
    )
    assert not result.isError
    mock_entities_protocol.entity_delete_attachment.assert_awaited_once_with(
        kind, "42", "17", auth=YandexAuth()
    )
