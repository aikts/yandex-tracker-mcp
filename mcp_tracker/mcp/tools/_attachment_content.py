"""Read a bounded attachment stream into MCP content."""

import base64
import codecs
import re
from contextlib import AbstractAsyncContextManager

from mcp.types import BlobResourceContents, EmbeddedResource, ImageContent, TextContent

from mcp_tracker.mcp.tools._attachment_progress import AttachmentProgress
from mcp_tracker.tracker.proto.types.attachments import AttachmentDownload

_XML_DECL_ENCODING = re.compile(
    rb"""<\?xml\s+(?:version\s*=\s*["']1\.\d+["']\s+)?"""
    rb"""encoding\s*=\s*(["'])([A-Za-z][A-Za-z0-9._-]*)\1"""
)


def _decode_text(data: bytearray, charset: str | None, mime_type: str) -> str | None:
    # UTF-32 LE starts with the UTF-16 LE marker, so check the longer BOM first.
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        charset = "utf-32"
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        charset = "utf-16"
    elif data.startswith(codecs.BOM_UTF8):
        charset = "utf-8-sig"
    elif not charset and (
        mime_type in {"text/xml", "application/xml"} or mime_type.endswith("+xml")
    ):
        # Preserve the bytes when the declaration itself is not ASCII-readable.
        if b"\0" in data[:4]:
            return None
        if declaration := _XML_DECL_ENCODING.match(data):
            charset = declaration[2].decode("ascii")
    try:
        return data.decode(charset or "utf-8")
    except (LookupError, UnicodeError):
        return None


async def read_attachment_content(
    source: AbstractAsyncContextManager[AttachmentDownload],
    *,
    resource_uri: str,
    progress: AttachmentProgress,
) -> list[TextContent | ImageContent | EmbeddedResource]:
    data = bytearray()
    async with source as download:
        async for chunk in download.chunks:
            data.extend(chunk)
            await progress.update(len(data))
        await progress.update(len(data), final=True)

    mime_type = (
        "image/jpeg" if download.mime_type == "image/jpg" else download.mime_type
    )
    blocks: list[TextContent | ImageContent | EmbeddedResource] = [
        TextContent(
            type="text",
            text=f"{download.metadata.name} ({mime_type}, {len(data)} bytes)",
        )
    ]

    if mime_type in {"image/jpeg", "image/png", "image/gif", "image/webp"}:
        blocks.append(
            ImageContent(
                type="image",
                mime_type=mime_type,
                data=base64.b64encode(data).decode("ascii"),
            )
        )
        return blocks

    if (
        mime_type.startswith("text/")
        or mime_type
        in {
            "application/json",
            "application/xml",
            "application/yaml",
            "application/x-yaml",
            "application/javascript",
        }
        or (
            not mime_type.startswith("image/") and mime_type.endswith(("+json", "+xml"))
        )
    ):
        decoded = _decode_text(data, download.charset, mime_type)
        if decoded is not None:
            blocks.append(TextContent(type="text", text=decoded))
            return blocks

    blocks.append(
        EmbeddedResource(
            type="resource",
            resource=BlobResourceContents(
                uri=resource_uri,
                mime_type=mime_type,
                blob=base64.b64encode(data).decode("ascii"),
            ),
        )
    )
    return blocks
