"""The user a trusted gateway names in the request header."""

from typing import Any

from mcp.server.fastmcp import Context

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.utils import get_yandex_auth
from mcp_tracker.settings import Settings


def caller_from_header(settings: Settings, ctx: Context[Any, AppContext]) -> str | None:
    request = ctx.request_context.request
    if not settings.tracker_user_header or request is None:
        return None
    return request.headers.get(settings.tracker_user_header, "").strip() or None


async def caller_uid(settings: Settings, ctx: Context[Any, AppContext]) -> int | None:
    caller = caller_from_header(settings, ctx)
    auth = get_yandex_auth(ctx)
    if caller is None or auth.token:
        return None
    user = await ctx.request_context.lifespan_context.users.user_get(caller, auth=auth)
    return user.uid if user else None
