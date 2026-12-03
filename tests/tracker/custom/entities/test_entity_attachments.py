from collections.abc import AsyncIterator

import pytest
from aioresponses import aioresponses

from mcp_tracker.tracker.custom.client import TrackerClient
from mcp_tracker.tracker.custom.errors import (
    EntityAttachmentNotFound,
    YandexTrackerError,
)
from mcp_tracker.tracker.proto.types.entities import EntityType
from tests.aioresponses_utils import RequestCapture

API = "https://api.tracker.yandex.net"
KINDS = ["goal", "project", "portfolio"]
FILE = {"id": "17", "name": "отчёт.txt", "size": 6, "mimetype": "text/plain"}
DOWNLOAD_PATH = "/v3/attachments/17/%D0%BE%D1%82%D1%87%D1%91%D1%82.txt"


async def file_chunks() -> AsyncIterator[bytes]:
    yield b"report"


@pytest.mark.parametrize("kind", KINDS)
async def test_list_and_download_entity_attachment(
    tracker_client: TrackerClient, kind: EntityType
) -> None:
    base = f"{API}/v3/entities/{kind}/42/attachments"
    with aioresponses() as mock:
        mock.get(base, payload=[FILE])
        mock.get(
            f"{base}/17",
            payload={**FILE, "content": f"api.tracker.yandex.net{DOWNLOAD_PATH}"},
        )
        mock.get(f"{API}{DOWNLOAD_PATH}", body=b"report", content_type="text/plain")
        attachments = await tracker_client.entity_get_attachments(kind, "42")
        assert [attachment.id for attachment in attachments] == ["17"]
        async with tracker_client.entity_open_attachment(
            kind, "42", "17", max_bytes=6
        ) as result:
            assert b"".join([chunk async for chunk in result.chunks]) == b"report"
            assert result.mime_type == "text/plain"


@pytest.mark.parametrize(
    ("content", "path"),
    [
        ("v3/attachments/17/file.txt", "/tracker/v3/attachments/17/file.txt"),
        ("/v3/attachments/17/file.txt", "/v3/attachments/17/file.txt"),
        (
            f"{API}/tracker/v3/attachments/17/file.txt",
            "/tracker/v3/attachments/17/file.txt",
        ),
        (
            "//api.tracker.yandex.net/v3/attachments/17/file.txt",
            "/v3/attachments/17/file.txt",
        ),
        (
            "api.tracker.yandex.net/tracker/v3/attachments/17/file.txt",
            "/tracker/v3/attachments/17/file.txt",
        ),
    ],
)
async def test_entity_download_uses_the_metadata_link_at_prefixed_api(
    content: str, path: str
) -> None:
    client = TrackerClient(
        token="test-token", org_id="test-org", base_url=f"{API}/tracker/"
    )
    try:
        with aioresponses() as mock:
            mock.get(
                f"{API}/tracker/v3/entities/goal/42/attachments/17",
                payload={**FILE, "content": content},
            )
            mock.get(API + path, body=b"report")
            async with client.entity_open_attachment(
                "goal", "42", "17", max_bytes=6
            ) as download:
                assert b"".join([chunk async for chunk in download.chunks]) == b"report"
    finally:
        await client.close()


@pytest.mark.parametrize(
    "content",
    [
        "https://example.invalid/v3/attachments/17/report.txt",
        f"{API}/v3/attachments/18/report.txt",
    ],
)
async def test_entity_download_rejects_an_unrelated_content_link(
    tracker_client: TrackerClient, content: str
) -> None:
    with aioresponses() as mock:
        mock.get(
            f"{API}/v3/entities/goal/42/attachments/17",
            payload={**FILE, "content": content},
        )
        with pytest.raises(
            YandexTrackerError, match="invalid entity attachment download link"
        ):
            async with tracker_client.entity_open_attachment(
                "goal", "42", "17", max_bytes=6
            ):
                pytest.fail("An unrelated content link must not be opened")
        assert len(mock.requests) == 1


@pytest.mark.parametrize("kind", KINDS)
async def test_upload_and_attach_uses_the_temporary_id(
    tracker_client: TrackerClient, kind: EntityType
) -> None:
    base = f"{API}/v3/entities/{kind}/42"
    capture = RequestCapture(
        status=201, payload={"id": "temporary-1", "name": "report.txt"}
    )
    with aioresponses() as mock:
        mock.post(
            f"{API}/v3/attachments?filename=report.txt", callback=capture.callback
        )
        mock.post(
            f"{base}/attachments/temporary-1?expand=attachments&notify=false",
            payload={"attachments": [FILE]},
        )
        result = await tracker_client.entity_add_attachment(
            kind, "42", content=file_chunks(), filename="report.txt", notify=False
        )
    assert [attachment.id for attachment in result] == ["17"]
    parts = await capture.last_request.get_multipart_parts(expect_unknown_size=True)
    assert len(parts) == 1
    assert parts[0].name == "file"
    assert parts[0].content == b"report"


async def test_entity_target_is_checked_when_attaching_the_temporary_file(
    tracker_client: TrackerClient,
) -> None:
    with aioresponses() as mock:
        mock.post(
            f"{API}/v3/attachments?filename=report.txt",
            status=201,
            payload={"id": "temporary-1", "name": "report.txt"},
        )
        mock.post(
            f"{API}/v3/entities/goal/42/attachments/temporary-1?expand=attachments",
            status=404,
        )
        with pytest.raises(EntityAttachmentNotFound, match="goal '42'"):
            await tracker_client.entity_add_attachment(
                "goal", "42", content=file_chunks(), filename="report.txt"
            )
        assert len(mock.requests) == 2


@pytest.mark.parametrize("kind", KINDS)
async def test_delete_entity_attachment(
    tracker_client: TrackerClient, kind: EntityType
) -> None:
    url = f"{API}/v3/entities/{kind}/42/attachments/17"
    with aioresponses() as mock:
        mock.delete(url, status=204)
        mock.delete(url, status=404)
        await tracker_client.entity_delete_attachment(kind, "42", "17")
        with pytest.raises(EntityAttachmentNotFound, match=f"17.*{kind}.*42"):
            await tracker_client.entity_delete_attachment(kind, "42", "17")
