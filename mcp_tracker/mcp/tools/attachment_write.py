"""Upload local temporary attachments to the configured Tracker organization."""

from pathlib import Path

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.params import LocalAttachmentFilename, LocalAttachmentPath
from mcp_tracker.mcp.tools._attachment_file import open_attachment
from mcp_tracker.mcp.tools._attachment_progress import AttachmentProgress
from mcp_tracker.mcp.utils import YandexAuthDependency
from mcp_tracker.tracker.proto.types.attachments import Attachment


def register_attachment_upload_tools(
    mcp: MCPServer[AppContext], attachments_dir: Path
) -> None:
    @mcp.tool(
        title="Upload Temporary Attachment",
        description="Upload a local file (вложение) to Yandex Tracker and return a "
        "single-use ID for creating an issue or attaching a file to a comment. "
        "Requires TRACKER_ATTACHMENT_UPLOAD_ENABLED.",
        annotations=ToolAnnotations(read_only_hint=False, idempotent_hint=False),
    )
    async def attachment_add_temporary_local(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        file_path: LocalAttachmentPath,
        filename: LocalAttachmentFilename = None,
    ) -> Attachment:
        async with open_attachment(
            attachments_dir,
            file_path,
            filename,
            progress=AttachmentProgress(ctx.report_progress),
        ) as (
            name,
            content,
        ):
            return await ctx.request_context.lifespan_context.attachments.upload_temporary_attachment(
                content=content, filename=name, auth=auth
            )
