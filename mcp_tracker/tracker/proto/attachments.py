"""Organization-scoped temporary attachments."""

from collections.abc import AsyncIterable
from typing import Protocol, runtime_checkable

from mcp_tracker.tracker.proto.common import YandexAuth
from mcp_tracker.tracker.proto.types.attachments import Attachment


@runtime_checkable
class AttachmentsProtocol(Protocol):
    async def upload_temporary_attachment(
        self,
        *,
        content: AsyncIterable[bytes],
        filename: str,
        auth: YandexAuth | None = None,
    ) -> Attachment: ...


class AttachmentsProtocolWrap(AttachmentsProtocol):
    """Pass through writes in cache-enabled mode."""

    def __init__(self, original: AttachmentsProtocol) -> None:
        self._original = original

    async def upload_temporary_attachment(
        self,
        *,
        content: AsyncIterable[bytes],
        filename: str,
        auth: YandexAuth | None = None,
    ) -> Attachment:
        return await self._original.upload_temporary_attachment(
            content=content, filename=filename, auth=auth
        )
