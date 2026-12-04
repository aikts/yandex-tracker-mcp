"""User-related MCP tools (read-only)."""

from typing import Annotated

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field
from thefuzz import process

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.errors import TrackerError
from mcp_tracker.mcp.params import PageParam, PerPageParam, UserID
from mcp_tracker.mcp.tools._pagination import iter_pages
from mcp_tracker.mcp.utils import YandexAuthDependency, set_non_needed_fields_null
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.types.pagination import PaginatedResult
from mcp_tracker.tracker.proto.types.users import User, UserFieldsEnum


def register_user_tools(_settings: Settings, mcp: MCPServer[AppContext]) -> None:
    """Register user-related tools (all read-only)."""

    @mcp.tool(
        title="Get All Users",
        description="Get information about user accounts registered in the organization.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def users_get_all(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        page: PageParam = 1,
        per_page: PerPageParam = 50,
        fields: Annotated[
            list[UserFieldsEnum] | None,
            Field(
                description="Fields to include in each user; omit to get all. Select "
                "only what you need.",
            ),
        ] = None,
    ) -> PaginatedResult[User]:
        result = await ctx.request_context.lifespan_context.users.users_list(
            per_page=per_page,
            page=page,
            auth=auth,
        )

        if fields is not None:
            set_non_needed_fields_null(result.values, {f.name for f in fields})

        return result

    @mcp.tool(
        title="Search Users",
        description="Search user based on login, email or real name (first or last name, or both). "
        "Returns either single user or multiple users if several match the query or an empty list "
        "if no users matched.",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def users_search(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        login_or_email_or_name: Annotated[
            str, Field(description="User login, email or real name to search for")
        ],
    ) -> list[User]:
        per_page = 100

        login_or_email_or_name = login_or_email_or_name.strip().lower()

        all_users: list[User] = []

        async for batch in iter_pages(
            lambda current_page: ctx.request_context.lifespan_context.users.users_list(
                per_page=per_page,
                page=current_page,
                auth=auth,
            ),
            page=None,
            per_page=per_page,
        ):
            for user in batch.values:
                if user.login and login_or_email_or_name == user.login.strip().lower():
                    return [user]

                if user.email and login_or_email_or_name == user.email.strip().lower():
                    return [user]

            all_users.extend(batch.values)

        names = {
            idx: f"{u.first_name} {u.last_name}" for idx, u in enumerate(all_users)
        }
        results = process.extractBests(
            login_or_email_or_name, names, score_cutoff=80, limit=3
        )
        matched_users = [all_users[idx] for name, score, idx in results]
        return matched_users

    @mcp.tool(
        title="Get User",
        description="Get information about a specific user by login or UID",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def user_get(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        user_id: UserID,
    ) -> User:
        user = await ctx.request_context.lifespan_context.users.user_get(
            user_id,
            auth=auth,
        )
        if user is None:
            raise TrackerError(f"User `{user_id}` not found.")

        return user

    @mcp.tool(
        title="Get Current User",
        description="Get information about the current authenticated user",
        annotations=ToolAnnotations(read_only_hint=True),
    )
    async def user_get_current(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
    ) -> User:
        return await ctx.request_context.lifespan_context.users.user_get_current(
            auth=auth,
        )
