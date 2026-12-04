"""Queue-related MCP tools (read-only)."""

import asyncio
from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.params import PageOrAllParam, PerPageParam, QueueID
from mcp_tracker.mcp.tools._access import check_queue_access, is_queue_allowed
from mcp_tracker.mcp.tools._pagination import collect_pages
from mcp_tracker.mcp.utils import YandexAuthDependency, set_non_needed_fields_null
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.types.components import Component
from mcp_tracker.tracker.proto.types.fields import GlobalField
from mcp_tracker.tracker.proto.types.pagination import PaginatedResult
from mcp_tracker.tracker.proto.types.queues import (
    Queue,
    QueueExpandOption,
    QueueFieldsEnum,
    QueueVersion,
)

# `expand` sections that are lists, and so can meaningfully come back empty.
EXPAND_SECTIONS = frozenset(
    {"projects", "components", "versions", "types", "workflows", "fields"}
)


def register_queue_tools(settings: Settings, mcp: MCPServer[AppContext]) -> None:
    """Register queue-related tools (all read-only)."""

    @mcp.tool(
        title="Get All Queues",
        description="Find all Yandex Tracker queues available to the user (a queue is "
        "a project in some sense). `page` defaults to None and fetches ALL pages; pass "
        "a page number only when the result does not fit the context window.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queues_get_all(
        ctx: Context[AppContext, Request],
        auth: YandexAuthDependency,
        fields: Annotated[
            list[QueueFieldsEnum] | None,
            Field(
                description="Fields to include in the response; omitting returns ALL "
                "of them (unlike project_find/portfolio_find/goal_find, which default "
                "to a small subset). key and name are usually enough.",
            ),
        ] = None,
        page: PageOrAllParam = None,
        per_page: PerPageParam = 100,
    ) -> PaginatedResult[Queue]:
        def allowed(queues: list[Queue]) -> list[Queue]:
            return [
                queue
                for queue in queues
                if queue.key is not None and is_queue_allowed(settings, queue.key)
            ]

        result = await collect_pages(
            lambda current_page: (
                ctx.request_context.lifespan_context.queues.queues_list(
                    per_page=per_page,
                    page=current_page,
                    auth=auth,
                )
            ),
            page=page,
            per_page=per_page,
            visible=allowed,
            restricted=bool(settings.tracker_limit_queues),
        )

        if fields is not None:
            set_non_needed_fields_null(result.values, {f.name for f in fields})

        return result

    @mcp.tool(
        title="Get Queue Tags",
        description="Get all tags for a specific Yandex Tracker queue",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queue_get_tags(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue_id: QueueID,
    ) -> list[str]:
        check_queue_access(settings, queue_id)
        return await ctx.request_context.lifespan_context.queues.queues_get_tags(
            queue_id,
            auth=auth,
        )

    @mcp.tool(
        title="Get Queue Versions",
        description="Get all versions for a specific Yandex Tracker queue",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queue_get_versions(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue_id: QueueID,
    ) -> list[QueueVersion]:
        check_queue_access(settings, queue_id)
        return await ctx.request_context.lifespan_context.queues.queues_get_versions(
            queue_id,
            auth=auth,
        )

    @mcp.tool(
        title="Get Queue Components",
        description="Get the components (in russian - 'компоненты') of a Yandex "
        "Tracker queue with lead, auto-assign flag and `version`. "
        "`queue_get_metadata` with expand=['components'] names them only (id and "
        "name); the id is what `issue_create` / `issue_update` take in `components`.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queue_get_components(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue_id: QueueID,
    ) -> list[Component]:
        check_queue_access(settings, queue_id)
        return await ctx.request_context.lifespan_context.queues.queues_get_components(
            queue_id,
            auth=auth,
        )

    @mcp.tool(
        title="Get Queue Fields",
        description="Get the fields configured on a Yandex Tracker queue (in russian - "
        "'поля очереди'), its local ones included; `schema.required` marks the "
        "mandatory ones. Not the whole registry: system fields such as `parent` or "
        "`estimation` are settable without appearing here, and `get_global_fields` "
        "lists every organization field.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queue_get_fields(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue_id: QueueID,
        include_local_fields: Annotated[
            bool,
            Field(
                description="Whether to include queue-specific local fields in the response. "
                "When True, makes parallel requests to get both global and local fields."
            ),
        ] = True,
    ) -> list[GlobalField]:
        check_queue_access(settings, queue_id)

        queues = ctx.request_context.lifespan_context.queues

        if not include_local_fields:
            return await queues.queues_get_fields(queue_id, auth=auth)

        async with asyncio.TaskGroup() as tg:
            global_fields_task = tg.create_task(
                queues.queues_get_fields(queue_id, auth=auth)
            )
            local_fields_task = tg.create_task(
                queues.queues_get_local_fields(queue_id, auth=auth)
            )
        return global_fields_task.result() + local_fields_task.result()

    @mcp.tool(
        title="Get Queue Metadata",
        description="Get detailed metadata about a specific Yandex Tracker queue: "
        "name, description, default type and priority, plus the sections named in "
        "`expand` (issue types with their resolutions, workflows, team, ...). Use "
        "expand=['issueTypesConfig'] for the resolutions `issue_close` needs.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def queue_get_metadata(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue_id: QueueID,
        expand: Annotated[
            list[QueueExpandOption] | None,
            Field(
                description="Optional list of fields to expand in the response. "
                "Available options: 'all', 'projects', 'components', 'versions', 'types', "
                "'team', 'workflows', 'fields', 'issueTypesConfig'. "
                "Use 'issueTypesConfig' to get available resolutions for each issue type. "
                "A requested section that the queue has nothing in comes back as an empty list."
            ),
        ] = None,
    ) -> Queue:
        check_queue_access(settings, queue_id)
        queue = await ctx.request_context.lifespan_context.queues.queue_get(
            queue_id,
            expand=expand,
            auth=auth,
        )

        # Tracker omits an expand section when the queue has nothing in it, which
        # reads the same as "expand did not work". Answer with an empty list so
        # the caller can tell the two apart.
        for option in expand or []:
            if option not in EXPAND_SECTIONS:
                continue
            if getattr(queue, option, None) is None:
                setattr(queue, option, [])

        return queue
