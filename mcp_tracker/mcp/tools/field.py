"""Global field and metadata MCP tools (read-only)."""

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.params import IssueID
from mcp_tracker.mcp.utils import YandexAuthDependency
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.types.fields import GlobalField
from mcp_tracker.tracker.proto.types.issue_types import IssueType
from mcp_tracker.tracker.proto.types.priorities import Priority
from mcp_tracker.tracker.proto.types.resolutions import Resolution
from mcp_tracker.tracker.proto.types.statuses import Status


def register_field_tools(_settings: Settings, mcp: MCPServer[AppContext]) -> None:
    """Register global field and metadata tools (all read-only)."""

    @mcp.tool(
        title="Get Global Fields",
        description="Get all global fields available in Yandex Tracker that can be used in issues",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def get_global_fields(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> list[GlobalField]:
        return await ctx.request_context.lifespan_context.fields.get_global_fields(
            auth=auth,
        )

    @mcp.tool(
        title="Get Statuses",
        description="Get all statuses available in Yandex Tracker that can be used in issues",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def get_statuses(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> list[Status]:
        return await ctx.request_context.lifespan_context.fields.get_statuses(
            auth=auth,
        )

    @mcp.tool(
        title="Get Issue Types",
        description="Get all issue types available in Yandex Tracker that can be used when creating or updating issues",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def get_issue_types(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> list[IssueType]:
        return await ctx.request_context.lifespan_context.fields.get_issue_types(
            auth=auth,
        )

    @mcp.tool(
        title="Get Priorities",
        description="Get the issue priority levels of Yandex Tracker - trivial, minor, "
        "normal, critical, blocker and whatever else the organization configured - "
        "with the `id` and `key` that `issue_create` and `issue_update` accept in "
        "`priority`. The list is organization-wide: a queue may still reject a "
        "priority it does not use.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def get_priorities(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> list[Priority]:
        return await ctx.request_context.lifespan_context.fields.get_priorities(
            auth=auth,
        )

    @mcp.tool(
        title="Get Resolutions",
        description="Get all resolutions available in Yandex Tracker that can be used when closing issues",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def get_resolutions(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> list[Resolution]:
        return await ctx.request_context.lifespan_context.fields.get_resolutions(
            auth=auth,
        )

    @mcp.tool(
        title="Get Issue URL",
        description="Get a Yandex Tracker issue url by its id",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def issue_get_url(
        issue_id: IssueID,
    ) -> str:
        return f"https://tracker.yandex.ru/{issue_id}"
