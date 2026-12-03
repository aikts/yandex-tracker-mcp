from collections.abc import AsyncIterator
from dataclasses import dataclass

from pydantic import AliasChoices, Field

from mcp_tracker.tracker.proto.types.base import (
    BaseTrackerEntity,
    NoneExcludedField,
    none_excluder,
)
from mcp_tracker.tracker.proto.types.mixins import CreatedMixin


class Attachment(CreatedMixin, BaseTrackerEntity):
    id: str
    name: str
    content: str | None = NoneExcludedField
    size: int | None = NoneExcludedField
    mimetype: str | None = Field(
        None,
        validation_alias=AliasChoices("mimeType", "mimetype"),
        serialization_alias="mimeType",
        exclude_if=none_excluder,
    )
    metadata: dict[str, str] | None = NoneExcludedField


@dataclass(frozen=True)
class AttachmentDownload:
    metadata: Attachment
    mime_type: str
    charset: str | None
    chunks: AsyncIterator[bytes]
