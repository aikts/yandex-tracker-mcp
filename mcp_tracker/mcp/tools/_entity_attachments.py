"""Shared MCP attachment tools for projects, portfolios, and goals."""

import json
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.errors import TrackerError
from mcp_tracker.mcp.params import (
    AttachmentID,
    EntityID,
    LocalAttachmentFilename,
    LocalAttachmentPath,
)
from mcp_tracker.mcp.tools._attachment_content import read_attachment_content
from mcp_tracker.mcp.tools._attachment_file import open_attachment, save_attachment
from mcp_tracker.mcp.tools._attachment_progress import AttachmentProgress
from mcp_tracker.mcp.utils import YandexAuthDependency
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.types.attachments import Attachment
from mcp_tracker.tracker.proto.types.entities import EntityType

ENTITY_TYPE_GUIDE = (
    "Use entity_type=project for a project (проект), portfolio for a portfolio "
    "(портфель), or goal for a goal (цель)."
)


class DownloadedEntityAttachment(BaseModel):
    entity_id: str
    attachment_id: str
    file_path: str = Field(
        description="Path relative to the local attachment directory."
    )
    original_name: str
    mime_type: str
    size: int


def _json_tool_result(data: dict[str, Any]) -> CallToolResult:
    return CallToolResult(
        structured_content=data,
        content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
    )


def register_entity_attachment_read_tools(
    settings: Settings, mcp: MCPServer[AppContext]
) -> None:
    local_dir = (
        settings.tracker_attachments_dir
        if settings.tracker_attachment_download_enabled
        and not settings.tracker_read_only
        and settings.transport == "stdio"
        else None
    )

    @mcp.tool(
        title="Get Entity Attachments",
        description=(
            "List Yandex Tracker attachments (вложения), read a file inline, or save it locally. "
            + ENTITY_TYPE_GUIDE
            + " Omit attachment_id for the list. Saving requires TRACKER_ATTACHMENT_DOWNLOAD_ENABLED and writable stdio."
        ),
        annotations=ToolAnnotations(
            read_only_hint=local_dir is None, destructive_hint=False
        ),
        structured_output=False,
    )
    async def entity_get_attachments(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_type: EntityType,
        entity_id: EntityID,
        attachment_id: Annotated[
            str | None,
            Field(
                description="Attachment ID from the entity's attachment list or comments. Omit to list files."
            ),
        ] = None,
        save_to_disk: Annotated[
            bool,
            Field(
                description="Save the attachment locally and return the relative path. Requires an attachment ID."
            ),
        ] = False,
    ) -> CallToolResult:
        entities = ctx.request_context.lifespan_context.entities
        if attachment_id is None:
            if save_to_disk:
                raise TrackerError(
                    "Pass attachment_id when saving an attachment to disk."
                )
            attachments = await entities.entity_get_attachments(
                entity_type, entity_id, auth=auth
            )
            return _json_tool_result(
                {
                    "result": [
                        item.model_dump(mode="json", by_alias=True)
                        for item in attachments
                    ]
                }
            )

        if not save_to_disk:
            content = await read_attachment_content(
                entities.entity_open_attachment(
                    entity_type,
                    entity_id,
                    attachment_id,
                    max_bytes=settings.tracker_attachment_inline_max_bytes,
                    auth=auth,
                ),
                resource_uri=f"tracker://entities/{entity_type}/{entity_id}/attachments/{attachment_id}",
                progress=AttachmentProgress(ctx.report_progress),
            )
            return CallToolResult(content=list(content))

        if local_dir is None:
            raise TrackerError(
                "Saving entity attachments requires writable stdio, "
                "TRACKER_ATTACHMENT_DOWNLOAD_ENABLED and TRACKER_ATTACHMENTS_DIR."
            )

        async with entities.entity_open_attachment(
            entity_type,
            entity_id,
            attachment_id,
            max_bytes=settings.tracker_attachment_download_max_bytes,
            timeout=settings.tracker_attachment_download_timeout,
            auth=auth,
        ) as download:
            file_path, size = await save_attachment(
                local_dir,
                download.metadata.name,
                download.chunks,
                progress=AttachmentProgress(ctx.report_progress),
            )
        saved = DownloadedEntityAttachment(
            entity_id=entity_id,
            attachment_id=attachment_id,
            file_path=file_path,
            original_name=download.metadata.name,
            mime_type=download.mime_type,
            size=size,
        )
        return _json_tool_result(saved.model_dump(mode="json"))


def register_entity_attachment_write_tools(
    settings: Settings, mcp: MCPServer[AppContext]
) -> None:
    @mcp.tool(
        title="Delete Entity Attachment",
        description=(
            "Delete one attachment (вложение) from a Yandex Tracker entity or one of its comments. "
            + ENTITY_TYPE_GUIDE
        ),
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def entity_delete_attachment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_type: EntityType,
        entity_id: EntityID,
        attachment_id: AttachmentID,
    ) -> None:
        await ctx.request_context.lifespan_context.entities.entity_delete_attachment(
            entity_type, entity_id, attachment_id, auth=auth
        )

    root = settings.tracker_attachments_dir
    if root is None or not settings.tracker_attachment_upload_enabled:
        return

    @mcp.tool(
        title="Attach Local File to Entity",
        description=(
            "Attach a local file (вложение) to a Yandex Tracker entity and return its attachment list. "
            + ENTITY_TYPE_GUIDE
            + " Requires TRACKER_ATTACHMENT_UPLOAD_ENABLED."
        ),
        annotations=ToolAnnotations(read_only_hint=False, idempotent_hint=False),
    )
    async def entity_add_attachment_local(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_type: EntityType,
        entity_id: EntityID,
        file_path: LocalAttachmentPath,
        filename: LocalAttachmentFilename = None,
        notify: Annotated[
            bool | None,
            Field(description="Notify entity participants. Tracker defaults to true."),
        ] = None,
    ) -> list[Attachment]:
        async with open_attachment(
            root, file_path, filename, progress=AttachmentProgress(ctx.report_progress)
        ) as (name, content):
            return await ctx.request_context.lifespan_context.entities.entity_add_attachment(
                entity_type,
                entity_id,
                content=content,
                filename=name,
                notify=notify,
                auth=auth,
            )
