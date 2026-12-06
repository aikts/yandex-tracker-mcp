"""Project write MCP tools (conditionally registered based on read-only mode)."""

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.params import (
    EntityChecklistItemAssigneeParam,
    EntityChecklistItemBeforeParam,
    EntityChecklistItemCheckedParam,
    EntityChecklistItemDeadlineParam,
    EntityChecklistItemIDParam,
    EntityChecklistItemsParam,
    EntityChecklistItemTextOptionalParam,
    EntityChecklistItemTextParam,
    EntityClientsParam,
    EntityCommentIDParam,
    EntityCommentMaillistSummoneesParam,
    EntityCommentParam,
    EntityCommentSummoneesParam,
    EntityCommentTextParam,
    EntityDescriptionParam,
    EntityEndParam,
    EntityFollowersParam,
    EntityID,
    EntityLeadParam,
    EntityParentEntityParam,
    EntityStartParam,
    EntitySummaryParam,
    EntitySummaryRequiredParam,
    EntityTagsParam,
    EntityTeamAccessParam,
    EntityTeamUsersParam,
    EntityVersionParam,
    EntityWithBoardParam,
    ProjectFieldsParam,
    ProjectPortfolioLinksParam,
    ProjectPortfolioStatusParam,
    TemporaryAttachmentIDs,
)
from mcp_tracker.mcp.utils import YandexAuthDependency
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.types.entities import ProjectEntity
from mcp_tracker.tracker.proto.types.issues import IssueComment


def register_project_write_tools(
    _settings: Settings, mcp: MCPServer[AppContext]
) -> None:
    """Register project write tools (not registered in read-only mode)."""

    @mcp.tool(
        title="Create Project",
        description="Create a Yandex Tracker project (in russian - 'проект') - an entity of "
        "the projects API, not a queue.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_create(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        summary: EntitySummaryRequiredParam,
        description: EntityDescriptionParam = None,
        lead: EntityLeadParam = None,
        team_users: EntityTeamUsersParam = None,
        clients: EntityClientsParam = None,
        followers: EntityFollowersParam = None,
        start: EntityStartParam = None,
        end: EntityEndParam = None,
        tags: EntityTagsParam = None,
        entity_status: ProjectPortfolioStatusParam = None,
        parent_entity: EntityParentEntityParam = None,
        team_access: EntityTeamAccessParam = None,
        links: ProjectPortfolioLinksParam = None,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_create(
            summary=summary,
            description=description,
            lead=lead,
            team_users=team_users,
            clients=clients,
            followers=followers,
            start=start,
            end=end,
            tags=tags,
            entity_status=entity_status,
            parent_entity=parent_entity,
            team_access=team_access,
            links=links,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Update Project",
        description="Update fields of an existing Yandex Tracker project.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_update(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        summary: EntitySummaryParam = None,
        description: EntityDescriptionParam = None,
        lead: EntityLeadParam = None,
        team_users: EntityTeamUsersParam = None,
        clients: EntityClientsParam = None,
        followers: EntityFollowersParam = None,
        start: EntityStartParam = None,
        end: EntityEndParam = None,
        tags: EntityTagsParam = None,
        entity_status: ProjectPortfolioStatusParam = None,
        parent_entity: EntityParentEntityParam = None,
        team_access: EntityTeamAccessParam = None,
        comment: EntityCommentParam = None,
        version: EntityVersionParam = None,
        links: ProjectPortfolioLinksParam = None,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_update(
            entity_id,
            summary=summary,
            description=description,
            lead=lead,
            team_users=team_users,
            clients=clients,
            followers=followers,
            start=start,
            end=end,
            tags=tags,
            entity_status=entity_status,
            parent_entity=parent_entity,
            team_access=team_access,
            comment=comment,
            version=version,
            links=links,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Project",
        description="Delete a Yandex Tracker project (in russian - 'проект'), optionally with "
        "its board. Cannot be undone.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def project_delete(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        with_board: EntityWithBoardParam = False,
    ) -> None:
        await ctx.request_context.lifespan_context.entities.project_delete(
            entity_id,
            with_board=with_board,
            auth=auth,
        )

    @mcp.tool(
        title="Add Project Comment",
        description="Add a comment to a Yandex Tracker project, e.g. "
        "entity_id='abc123'. To mention or call people so they get notified, use "
        "`summonees` - '@login' in the text notifies nobody.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_add_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        text: EntityCommentTextParam,
        summonees: EntityCommentSummoneesParam = None,
        maillist_summonees: EntityCommentMaillistSummoneesParam = None,
        attachment_ids: TemporaryAttachmentIDs = None,
    ) -> IssueComment:
        return await ctx.request_context.lifespan_context.entities.project_add_comment(
            entity_id,
            text=text,
            attachment_ids=attachment_ids,
            summonees=summonees,
            maillist_summonees=maillist_summonees,
            auth=auth,
        )

    @mcp.tool(
        title="Update Project Comment",
        description="Update an existing comment on a Yandex Tracker project. To "
        "mention or call people, use `summonees`, not '@login' in the text.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_update_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        comment_id: EntityCommentIDParam,
        text: EntityCommentTextParam,
        summonees: EntityCommentSummoneesParam = None,
        maillist_summonees: EntityCommentMaillistSummoneesParam = None,
        attachment_ids: TemporaryAttachmentIDs = None,
    ) -> IssueComment:
        return (
            await ctx.request_context.lifespan_context.entities.project_update_comment(
                entity_id,
                comment_id,
                text=text,
                attachment_ids=attachment_ids,
                summonees=summonees,
                maillist_summonees=maillist_summonees,
                auth=auth,
            )
        )

    @mcp.tool(
        title="Delete Project Comment",
        description="Delete a comment from a Yandex Tracker project.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def project_delete_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        comment_id: EntityCommentIDParam,
    ) -> None:
        return (
            await ctx.request_context.lifespan_context.entities.project_delete_comment(
                entity_id,
                comment_id,
                auth=auth,
            )
        )

    @mcp.tool(
        title="Add Project Checklist Item",
        description="Add a checklist item to a Yandex Tracker project, e.g. "
        "entity_id='abc123'. Returns the full updated entity; request "
        "`checklistItems` via `fields` to see the new item.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_add_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        text: EntityChecklistItemTextParam,
        checked: EntityChecklistItemCheckedParam = None,
        assignee: EntityChecklistItemAssigneeParam = None,
        deadline: EntityChecklistItemDeadlineParam = None,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_add_checklist_item(
            entity_id,
            text=text,
            checked=checked,
            assignee=assignee,
            deadline=deadline,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Update Project Checklist Item",
        description="Update (partial) a checklist item on a Yandex Tracker project.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_update_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        checklist_item_id: EntityChecklistItemIDParam,
        text: EntityChecklistItemTextOptionalParam = None,
        checked: EntityChecklistItemCheckedParam = None,
        assignee: EntityChecklistItemAssigneeParam = None,
        deadline: EntityChecklistItemDeadlineParam = None,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_update_checklist_item(
            entity_id,
            checklist_item_id,
            text=text,
            checked=checked,
            assignee=assignee,
            deadline=deadline,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Move Project Checklist Item",
        description="Reorder a checklist item on a Yandex Tracker project by moving it "
        "before another item.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_move_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        checklist_item_id: EntityChecklistItemIDParam,
        before: EntityChecklistItemBeforeParam,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_move_checklist_item(
            entity_id,
            checklist_item_id,
            before=before,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Project Checklist Item",
        description="Delete a single checklist item from a Yandex Tracker project.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def project_delete_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        checklist_item_id: EntityChecklistItemIDParam,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_delete_checklist_item(
            entity_id,
            checklist_item_id,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Update Project Checklist",
        description="Edit existing checklist items of a Yandex Tracker project by id. "
        "Only the fields you set change; unlisted items and unset fields stay as they "
        "are. Use *_add_checklist_item / *_delete_checklist_item to add or remove "
        "items.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def project_update_checklist(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        items: EntityChecklistItemsParam,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_update_checklist(
            entity_id,
            items=items,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Project Checklist",
        description="Delete the entire checklist from a Yandex Tracker project.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def project_delete_checklist(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        entity_id: EntityID,
        fields: ProjectFieldsParam = None,
    ) -> ProjectEntity:
        return await ctx.request_context.lifespan_context.entities.project_delete_checklist(
            entity_id,
            fields=[f.value for f in fields] if fields is not None else None,
            auth=auth,
        )
