import asyncio
import base64
import errno
import io
import os
import subprocess
import sys
import threading
from collections.abc import AsyncIterable, AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from unittest.mock import AsyncMock
from uuid import UUID

import anyio
import httpx2
import pytest
from aiohttp import ClientOSError
from anyio import AsyncFile
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer
from mcp.types import BlobResourceContents, EmbeddedResource, ImageContent, TextContent

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.errors import TrackerError
from mcp_tracker.mcp.tools import _attachment_file
from mcp_tracker.mcp.tools._attachment_file import (
    open_attachment,
    save_attachment,
)
from mcp_tracker.tracker.custom.errors import AttachmentTooLarge
from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.attachments import Attachment, AttachmentDownload
from mcp_tracker.tracker.proto.types.issues import (
    Issue,
    IssueAttachment,
    IssueAttachmentReference,
    IssueComment,
)
from tests.mcp.conftest import get_tool_result_content

PARAMS = {"issue_id": "TEST-123", "attachment_id": "17"}
# CP1251 encodes В© as the same bytes UTF-8 uses for ©.
XML_TEXT = "<?xml version='1.0' encoding='windows-1251'?><title>В©</title>"


@pytest.fixture
def mock_download(mock_issues_protocol: AsyncMock) -> AttachmentDownload:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"first"
        yield b" second"

    download = AttachmentDownload(
        IssueAttachment.model_construct(id="17", name="source.png"),
        mime_type="image/png",
        charset=None,
        chunks=chunks(),
    )

    @asynccontextmanager
    async def open_download(
        *_args: object, **_kwargs: object
    ) -> AsyncIterator[AttachmentDownload]:
        yield download

    mock_issues_protocol.issue_open_attachment.side_effect = open_download
    return download


@pytest.mark.parametrize(
    ("mime", "charset", "payload", "expected"),
    [
        ("image/png", None, b"\x89PNG\x00", "image"),
        ("image/jpg", None, b"jpeg", "image"),
        ("image/tiff", None, b"tiff", "blob"),
        ("image/svg+xml", None, b"<svg/>", "blob"),
        ("text/plain", None, "Привет".encode("utf-8-sig"), "Привет"),
        ("text/plain", None, "Привет".encode("utf-16"), "Привет"),
        ("text/plain", None, "Привет".encode("utf-32"), "Привет"),
        ("text/plain", None, b"\xff\xfe\x00", "blob"),
        ("text/plain", None, b"\xff\x00", "blob"),
        ("text/plain", "unknown-charset", b"\xff", "blob"),
        ("text/plain", "windows-1251", "Привет".encode("cp1251"), "Привет"),
        ("application/xml", None, XML_TEXT.encode("cp1251"), XML_TEXT),
        ("text/xml", None, XML_TEXT.encode("cp1251"), XML_TEXT),
        ("application/atom+xml", None, XML_TEXT.encode("cp1251"), XML_TEXT),
        ("application/xml", "utf-8", XML_TEXT.encode(), XML_TEXT),
        ("application/xml", None, XML_TEXT.encode("utf-8-sig"), XML_TEXT),
        (
            "application/xml",
            None,
            b"<?xml version='1.0' encoding='unknown'?><r/>",
            "blob",
        ),
        (
            "application/xml",
            None,
            "<?xml version='1.0' encoding='UTF-16LE'?><r/>".encode("utf-16-le"),
            "blob",
        ),
        ("text/plain", None, XML_TEXT.encode(), XML_TEXT),
        ("application/octet-stream", None, b"\xff\x00", "blob"),
    ],
)
async def test_inline_content(
    client_session: Client,
    mock_issues_protocol: AsyncMock,
    mime: str,
    charset: str | None,
    payload: bytes,
    expected: str,
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield payload

    @asynccontextmanager
    async def open_download(
        *_args: object, **_kwargs: object
    ) -> AsyncIterator[AttachmentDownload]:
        yield AttachmentDownload(
            IssueAttachment.model_construct(id="17", name="fixture"),
            mime_type=mime,
            charset=charset,
            chunks=chunks(),
        )

    mock_issues_protocol.issue_open_attachment.side_effect = open_download
    result = await client_session.call_tool("issue_get_attachment_content", PARAMS)

    assert not result.is_error
    assert result.structured_content is None
    _, content = result.content
    if expected == "image":
        assert isinstance(content, ImageContent)
        assert content.mime_type == ("image/jpeg" if mime == "image/jpg" else mime)
        assert base64.b64decode(content.data) == payload
    elif expected == "blob":
        assert isinstance(content, EmbeddedResource)
        assert isinstance(content.resource, BlobResourceContents)
        assert base64.b64decode(content.resource.blob) == payload
    else:
        assert isinstance(content, TextContent)
        assert content.text == expected

    mock_issues_protocol.issue_open_attachment.assert_called_once_with(
        "TEST-123",
        "17",
        max_bytes=1024 * 1024,
        auth=YandexAuth(),
    )


@pytest.mark.parametrize(
    "tool", ["issue_get_attachment_content", "issue_download_attachment_local"]
)
async def test_download_respects_queue_allow_list(
    client_session_with_limits: Client,
    mock_issues_protocol: AsyncMock,
    tool: str,
) -> None:
    result = await client_session_with_limits.call_tool(tool, PARAMS)
    assert result.is_error
    mock_issues_protocol.issue_open_attachment.assert_not_called()


@pytest.mark.parametrize("request_progress", [False, True])
async def test_local_download_path_can_be_uploaded(
    client_session: Client,
    mock_issues_protocol: AsyncMock,
    mock_download: AttachmentDownload,
    upload_root: Path,
    sample_attachment: IssueAttachment,
    request_progress: bool,
) -> None:
    updates: list[tuple[float, float | None]] = []

    async def report(progress: float, total: float | None, message: str | None) -> None:
        updates.append((progress, total))

    callback = report if request_progress else None
    result = await client_session.call_tool(
        "issue_download_attachment_local", PARAMS, progress_callback=callback
    )
    assert not result.is_error
    content = get_tool_result_content(result)
    path = content["file_path"]
    assert not Path(path).is_absolute()
    assert content["original_name"] == mock_download.metadata.name
    assert content["mime_type"] == "image/png"
    assert content["size"] == 12
    assert (upload_root / path).read_bytes() == b"first second"
    assert updates == ([(5, None), (12, None)] if request_progress else [])
    updates.clear()
    mock_issues_protocol.issue_open_attachment.assert_called_once_with(
        "TEST-123",
        "17",
        max_bytes=128 * 1024 * 1024,
        timeout=300.0,
        auth=YandexAuth(),
    )

    async def receive(
        issue_id: str, *, content: AsyncIterator[bytes], filename: str, auth: YandexAuth
    ) -> IssueAttachment:
        assert issue_id == "TEST-123"
        assert filename == path
        assert b"".join([chunk async for chunk in content]) == b"first second"
        return sample_attachment

    mock_issues_protocol.issue_add_attachment.side_effect = receive
    uploaded = await client_session.call_tool(
        "issue_add_attachment_local",
        {"issue_id": "TEST-123", "file_path": path},
        progress_callback=callback,
    )
    assert not uploaded.is_error
    assert updates == ([(12, 12)] if request_progress else [])


async def test_client_cancellation_removes_partial_download(
    mcp_server: MCPServer[AppContext],
    mock_issues_protocol: AsyncMock,
    upload_root: Path,
) -> None:
    first_write = anyio.Event()
    stream_closed = anyio.Event()

    async def chunks() -> AsyncIterator[bytes]:
        yield b"first"
        await anyio.sleep_forever()

    @asynccontextmanager
    async def open_download(
        *_args: object, **_kwargs: object
    ) -> AsyncIterator[AttachmentDownload]:
        try:
            yield AttachmentDownload(
                IssueAttachment.model_construct(id="17", name="fixture"),
                "application/octet-stream",
                None,
                chunks(),
            )
        finally:
            stream_closed.set()

    async def report(progress: float, total: float | None, message: str | None) -> None:
        assert progress == 5
        first_write.set()

    mock_issues_protocol.issue_open_attachment.side_effect = open_download
    async with Client(mcp_server) as client:

        async def download() -> None:
            await client.call_tool(
                "issue_download_attachment_local", PARAMS, progress_callback=report
            )

        with anyio.fail_after(5):
            async with anyio.create_task_group() as group:
                group.start_soon(download)
                await first_write.wait()
                group.cancel_scope.cancel()
            await stream_closed.wait()
    assert list(upload_root.iterdir()) == []


@pytest.mark.parametrize("json_response", [False, True])
async def test_inline_progress_over_http(
    mcp_server: MCPServer[AppContext],
    mock_download: AttachmentDownload,
    json_response: bool,
) -> None:
    updates: list[float] = []

    async def report(progress: float, total: float | None, message: str | None) -> None:
        updates.append(progress)

    app = mcp_server.streamable_http_app(
        stateless_http=True, json_response=json_response
    )
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http,
    ):
        transport = streamable_http_client(
            "http://127.0.0.1:8000/mcp", http_client=http
        )
        async with Client(
            transport, mode="2026-07-28", read_timeout_seconds=5
        ) as client:
            result = await client.call_tool(
                "issue_get_attachment_content", PARAMS, progress_callback=report
            )

    assert not result.is_error
    assert updates == ([] if json_response else [5, 12])


@pytest.mark.parametrize("write_tool", ["issue_add_comment", "issue_update_comment"])
async def test_local_attachment_can_be_attached_to_a_comment(
    client_session: Client,
    mock_issues_protocol: AsyncMock,
    mock_attachments_protocol: AsyncMock,
    upload_root: Path,
    write_tool: str,
) -> None:
    (upload_root / "report.png").write_bytes(b"fixture")
    temporary = Attachment.model_construct(id="4159", name="report.png")

    async def upload(
        *, content: AsyncIterable[bytes], filename: str, auth: YandexAuth
    ) -> Attachment:
        assert b"".join([chunk async for chunk in content]) == b"fixture"
        assert filename == "report.png"
        assert auth == YandexAuth()
        return temporary

    mock_attachments_protocol.upload_temporary_attachment.side_effect = upload
    write = getattr(mock_issues_protocol, write_tool)
    write.return_value = IssueComment.model_construct(
        id=10,
        attachments=[
            IssueAttachmentReference.model_construct(id="17", display="report.png")
        ],
    )

    staged = await client_session.call_tool(
        "attachment_add_temporary_local",
        {"file_path": "report.png"},
    )
    assert not staged.is_error
    attachment_id = get_tool_result_content(staged)["id"]
    args: dict[str, str | int | list[str]] = {
        "issue_id": "TEST-123",
        "text": "Report",
        "attachment_ids": [attachment_id],
    }
    if write_tool == "issue_update_comment":
        args["comment_id"] = 10

    result = await client_session.call_tool(write_tool, args)

    assert not result.is_error
    assert write.call_args.kwargs["attachment_ids"] == ["4159"]
    assert get_tool_result_content(result)["attachments"][0]["id"] == "17"


async def test_staged_file_can_be_attached_at_issue_creation(
    client_session: Client,
    mock_issues_protocol: AsyncMock,
    mock_attachments_protocol: AsyncMock,
    upload_root: Path,
) -> None:
    (upload_root / "report.txt").write_text("report", encoding="utf-8")
    mock_attachments_protocol.upload_temporary_attachment.return_value = (
        Attachment.model_construct(id="4159", name="report.txt")
    )
    mock_issues_protocol.issue_create.return_value = Issue.model_construct(
        key="TEST-123"
    )
    staged = await client_session.call_tool(
        "attachment_add_temporary_local",
        {"file_path": "report.txt"},
    )
    assert not staged.is_error
    attachment_id = get_tool_result_content(staged)["id"]
    result = await client_session.call_tool(
        "issue_create",
        {"queue": "TEST", "summary": "New", "attachment_ids": [attachment_id]},
    )
    assert not result.is_error
    assert mock_issues_protocol.issue_create.call_args.kwargs["attachment_ids"] == [
        "4159"
    ]


async def test_staged_file_does_not_bypass_queue_access_on_issue_creation(
    client_session_with_limits: Client,
    mock_issues_protocol: AsyncMock,
    mock_attachments_protocol: AsyncMock,
    upload_root: Path,
) -> None:
    (upload_root / "report.txt").write_text("report", encoding="utf-8")
    mock_attachments_protocol.upload_temporary_attachment.return_value = (
        Attachment.model_construct(id="4159", name="report.txt")
    )
    staged = await client_session_with_limits.call_tool(
        "attachment_add_temporary_local",
        {"file_path": "report.txt"},
    )
    assert not staged.is_error
    attachment_id = get_tool_result_content(staged)["id"]
    result = await client_session_with_limits.call_tool(
        "issue_create",
        {"queue": "RESTRICTED", "summary": "New", "attachment_ids": [attachment_id]},
    )
    assert result.is_error
    mock_issues_protocol.issue_create.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        AttachmentTooLarge(1),
        ClientOSError(errno.ECONNRESET, "connection reset"),
        asyncio.CancelledError(),
    ],
)
async def test_partial_download_is_removed(
    upload_root: Path, error: BaseException
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"first"
        raise error

    with pytest.raises(type(error)) as caught:
        await save_attachment(upload_root, "file.png", chunks())

    assert caught.value is error
    assert list(upload_root.iterdir()) == []


async def test_publishing_never_overwrites_existing_file(
    upload_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed_id = UUID(int=1)
    monkeypatch.setattr(_attachment_file, "uuid4", lambda: fixed_id)
    existing = upload_root / f"{fixed_id.hex}.txt"
    existing.write_bytes(b"original")
    with pytest.raises(TrackerError, match="Could not save"):
        await save_attachment(upload_root, "report.txt", mock_chunks())
    assert existing.read_bytes() == b"original"
    assert list(upload_root.iterdir()) == [existing]


@pytest.mark.skipif(
    not (hasattr(os, "O_SEARCH") or hasattr(os, "O_PATH")),
    reason="The platform must expose search-only directory handles",
)
async def test_local_attachments_only_need_search_permission_on_ancestors(
    tmp_path: Path,
) -> None:
    parent = tmp_path.resolve() / "team"
    root = parent / "attachments"
    root.mkdir(parents=True)
    parent.chmod(0o111)
    try:
        root.chmod(0o300)
        if os.access(parent, os.R_OK):
            pytest.skip("The current user can bypass directory permissions")
        name, size = await save_attachment(root, "report.txt", mock_chunks())
        assert size == 4
        async with open_attachment(root, name) as (_, chunks):
            assert b"".join([chunk async for chunk in chunks]) == b"data"
    finally:
        parent.chmod(0o700)
        root.chmod(0o700)


@pytest.mark.skipif(sys.platform != "win32", reason="Extended paths require Windows")
async def test_extended_windows_directory_supports_upload_and_download(
    upload_root: Path,
) -> None:
    root = Path("\\\\?\\" + str(upload_root.resolve(strict=True)))
    name, size = await save_attachment(root, "report.txt", mock_chunks())
    async with open_attachment(root, name) as (_, chunks):
        assert b"".join([chunk async for chunk in chunks]) == b"data"
    assert size == 4


@pytest.mark.skipif(sys.platform != "win32", reason="Windows rename protection")
async def test_download_pins_ancestors_until_cleanup(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    root = parent / "attachments"
    root.mkdir(parents=True)
    moved = tmp_path / "renamed"

    async def chunks() -> AsyncIterator[bytes]:
        with pytest.raises(PermissionError):
            parent.rename(moved)
        yield b"data"

    name, _ = await save_attachment(root, "report.txt", chunks())
    parent.rename(moved)
    assert (moved / "attachments" / name).read_bytes() == b"data"


async def test_symlink_cannot_redirect_local_download(
    upload_root: Path, tmp_path: Path
) -> None:
    from_path = upload_root.with_name("actual")
    upload_root.rename(from_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        upload_root.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks are unavailable")
    with pytest.raises(TrackerError, match="Could not save"):
        await save_attachment(upload_root, "file.png", mock_chunks())

    assert list(outside.iterdir()) == []


async def mock_chunks() -> AsyncIterator[bytes]:
    yield b"data"


async def test_upload_file_is_closed_on_cancellation(
    upload_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (upload_root / "fixture.bin").write_bytes(b"fixture")
    real_open = _attachment_file.open_async_file
    files: list[AsyncFile[bytes]] = []

    async def record_open(
        path: str, mode: Literal["rb"], *, opener: Callable[[str, int], int]
    ) -> AsyncFile[bytes]:
        file = await real_open(path, mode, opener=opener)
        files.append(file)
        return file

    monkeypatch.setattr(_attachment_file, "open_async_file", record_open)
    with anyio.CancelScope() as scope:
        async with open_attachment(upload_root, "fixture.bin") as (name, chunks):
            assert name == "fixture.bin"
            assert await anext(chunks) == b"fixture"
            scope.cancel()
            await anyio.sleep(0)

    assert len(files) == 1
    assert files[0].wrapped.closed


async def test_cancellation_waits_for_the_inflight_disk_write(
    upload_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop = asyncio.get_running_loop()
    write_started = anyio.Event()
    release_write = threading.Event()
    order: list[str] = []
    cancel_scope = anyio.CancelScope()

    def open_slow_file(
        path: Path, mode: str, *, opener: Callable[[str, int], int]
    ) -> SimpleNamespace:
        file = io.FileIO(path, mode, opener=opener)

        def write(data: bytes) -> int:
            loop.call_soon_threadsafe(write_started.set)
            assert release_write.wait(timeout=5)
            count = file.write(data)
            order.append("written")
            return count

        def close() -> None:
            order.append("closed")
            file.close()

        return SimpleNamespace(write=write, close=close)

    async def download() -> None:
        with cancel_scope:
            await save_attachment(upload_root, "file.png", mock_chunks())
            pytest.fail("A cancelled download published a file")

    monkeypatch.setattr(_attachment_file, "open", open_slow_file, raising=False)
    with anyio.fail_after(5):
        async with anyio.create_task_group() as group:
            group.start_soon(download)
            try:
                await write_started.wait()
                cancel_scope.cancel()
                await anyio.wait_all_tasks_blocked()
                assert order == []
            finally:
                release_write.set()
    assert order == ["written", "closed"]
    assert list(upload_root.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS junctions require Windows")
@pytest.mark.parametrize("operation", ["upload", "download"])
async def test_junction_cannot_redirect_local_files(
    upload_root: Path, tmp_path: Path, operation: str
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    link = upload_root / "junction"
    subprocess.run(
        ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
        check=True,
        capture_output=True,
    )

    if operation == "upload":
        (outside / "fixture.txt").write_bytes(b"fixture")
        with pytest.raises(TrackerError, match="Could not open"):
            async with open_attachment(upload_root, "junction/fixture.txt"):
                pytest.fail("Upload opened a file through a junction")
    else:
        with pytest.raises(TrackerError, match="Could not save"):
            await save_attachment(link, "file.png", mock_chunks())
        assert list(outside.iterdir()) == []


async def test_delete_issue_attachment(
    client_session: Client, mock_issues_protocol: AsyncMock
) -> None:
    result = await client_session.call_tool("issue_delete_attachment", PARAMS)
    assert not result.is_error
    mock_issues_protocol.issue_delete_attachment.assert_awaited_once_with(
        "TEST-123", "17", auth=YandexAuth()
    )


async def test_delete_attachment_respects_queue_allow_list(
    client_session_with_limits: Client, mock_issues_protocol: AsyncMock
) -> None:
    result = await client_session_with_limits.call_tool(
        "issue_delete_attachment", PARAMS
    )
    assert result.is_error
    mock_issues_protocol.issue_delete_attachment.assert_not_awaited()


@pytest.mark.parametrize("issue_id", ["readonly-1", "123"])
async def test_delete_attachment_requires_a_writable_issue_key(
    client_session_with_read_only_queues: Client,
    mock_issues_protocol: AsyncMock,
    issue_id: str,
) -> None:
    result = await client_session_with_read_only_queues.call_tool(
        "issue_delete_attachment", {**PARAMS, "issue_id": issue_id}
    )
    assert result.is_error
    mock_issues_protocol.issue_delete_attachment.assert_not_awaited()
