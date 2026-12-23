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


async def sign_comment(
    settings: Settings, ctx: Context[Any, AppContext], text: str
) -> str:
    caller = caller_from_header(settings, ctx)
    auth = get_yandex_auth(ctx)
    if not settings.tracker_comment_signature_enabled or caller is None or auth.token:
        return text
    user = await ctx.request_context.lifespan_context.users.user_get(caller, auth=auth)
    signature = f"**{(user and user.display) or caller}:**"
    return text if text.startswith(signature) else f"{signature}\n\n{text}"
