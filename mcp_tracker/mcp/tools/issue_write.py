"""Issue write MCP tools (conditionally registered based on read-only mode)."""

import datetime
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import (
    AcceptedElicitation,
    Context,
    Elicit,
    ElicitationResult,
    MCPServer,
    Resolve,
)
from mcp.types import ToolAnnotations
from mcp.types.version import MODERN_PROTOCOL_VERSIONS
from pydantic import BaseModel, Field, create_model

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.errors import TrackerError
from mcp_tracker.mcp.params import (
    AttachmentID,
    IssueChecklistItemAssigneeParam,
    IssueChecklistItemCheckedParam,
    IssueChecklistItemClearAssigneeParam,
    IssueChecklistItemClearDeadlineParam,
    IssueChecklistItemDeadlineParam,
    IssueChecklistItemIDParam,
    IssueChecklistItemsParam,
    IssueChecklistItemTextParam,
    IssueComponentsParam,
    IssueComponentsUpdateParam,
    IssueDeadlineParam,
    IssueFollowersParam,
    IssueFollowersUpdateParam,
    IssueID,
    IssueParentParam,
    IssueProjectParam,
    IssueSprintParam,
    IssueTagsParam,
    LocalAttachmentFilename,
    LocalAttachmentPath,
    MarkupTypeParam,
    TemporaryAttachmentIDs,
)
from mcp_tracker.mcp.tools._access import (
    check_issue_access,
    check_queue_access,
    checked_create_queue,
    queue_checks_needed,
)
from mcp_tracker.mcp.tools._attachment_file import (
    open_attachment,
    save_attachment,
)
from mcp_tracker.mcp.tools._attachment_progress import AttachmentProgress
from mcp_tracker.mcp.utils import YandexAuthDependency
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.custom.issue_attachment_paths import (
    validate_attachment_issue_key,
)
from mcp_tracker.tracker.proto.types.inputs import (
    IssuePriorityRef,
    IssueTypeRef,
)
from mcp_tracker.tracker.proto.types.issues import (
    ChecklistItem,
    Issue,
    IssueAttachment,
    IssueComment,
    IssueLink,
    IssueLinkRelationship,
    IssueTransition,
    Worklog,
)


class IssueMoveOptions(BaseModel):
    """The boolean options of `issue_move`, as confirmed by the user."""

    notify: bool = Field(
        description="Notify users referenced in the issue's fields of the move.",
    )
    notify_author: bool = Field(
        description="Notify the issue author of the move.",
    )
    move_all_fields: bool = Field(
        description="Carry over versions, components and projects when matching "
        "ones exist in the target queue (otherwise they are cleared).",
    )
    initial_status: bool = Field(
        description="Reset the issue status to the initial value (use when the "
        "target queue has a different workflow).",
    )


def _prefilled(name: str, value: bool) -> tuple[type[bool], Any]:
    """A field definition for `create_model` seeded with the value the caller passed."""
    return (
        bool,
        Field(
            default=value, description=IssueMoveOptions.model_fields[name].description
        ),
    )


def _check_attachment_write_access(settings: Settings, issue_id: str) -> None:
    validate_attachment_issue_key(issue_id)
    check_issue_access(settings, issue_id, write=True)


def _move_options_resolver(
    settings: Settings,
) -> Callable[..., Awaitable[IssueMoveOptions | Elicit[IssueMoveOptions]]]:
    """Build the resolver of `issue_move`'s `options` for the given settings.

    A resolver runs before the tool body, so the access checks are repeated here:
    an issue or queue the settings restrict is refused before the user is asked to
    confirm a move the body would reject anyway.
    """

    async def confirm_move_options(
        ctx: Context,
        issue_id: str,
        queue: str,
        notify: bool,
        notify_author: bool,
        move_all_fields: bool,
        initial_status: bool,
    ) -> IssueMoveOptions | Elicit[IssueMoveOptions]:
        """Confirm the boolean options of `issue_move` with the user.

        When the client can be asked, the user is asked to confirm the options
        before the (irreversible) move. The form is seeded with the values passed
        by the caller so the user only adjusts what they need to. A client that
        cannot be asked gets those values without a round-trip - the SDK would
        otherwise answer the whole call with a JSON-RPC error, which is not a
        tool result the model can read:

        - no form elicitation: the SDK's own gate counts a bare `elicitation: {}`
          as form support and a url-only one as none, so the same rule is applied
          here - a url-only client returning `Elicit` would be refused with
          `MISSING_REQUIRED_CLIENT_CAPABILITY`;
        - a legacy (< 2026-07-28) connection without a back-channel: below
          2026-07-28 the question is a standalone server->client request, which
          the stateless / JSON-response streamable-http transport this server
          runs cannot deliver (`NoBackChannelError`). Modern connections carry
          the question in the tool result instead and are not affected.
        """
        check_issue_access(settings, issue_id, write=True)
        check_queue_access(settings, queue, write=True)

        capabilities = ctx.client_capabilities
        elicitation = capabilities.elicitation if capabilities is not None else None
        supports_form = elicitation is not None and (
            elicitation.form is not None or elicitation.url is None
        )
        legacy = ctx.protocol_version not in MODERN_PROTOCOL_VERSIONS
        if not supports_form or (legacy and not ctx.session.can_send_request):
            return IssueMoveOptions(
                notify=notify,
                notify_author=notify_author,
                move_all_fields=move_all_fields,
                initial_status=initial_status,
            )

        schema = create_model(
            "IssueMoveOptions",
            __base__=IssueMoveOptions,
            notify=_prefilled("notify", notify),
            notify_author=_prefilled("notify_author", notify_author),
            move_all_fields=_prefilled("move_all_fields", move_all_fields),
            initial_status=_prefilled("initial_status", initial_status),
        )
        return Elicit(
            f"Confirm the options for moving issue {issue_id} to queue {queue}.",
            schema,
        )

    return confirm_move_options


def register_issue_write_tools(settings: Settings, mcp: MCPServer[AppContext]) -> None:
    """Register issue write tools (not registered in read-only mode)."""

    @mcp.tool(
        title="Execute Issue Transition",
        description="Execute a status transition for a Yandex Tracker issue. Call "
        "`issue_get_transitions` first and pass one of the ids it returned - the API "
        "rejects anything else. Returns the transitions available in the new status.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_execute_transition(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        transition_id: Annotated[
            str,
            Field(
                description="The transition ID to execute. Must be one of the IDs returned by issue_get_transitions tool."
            ),
        ],
        comment: Annotated[
            str | None,
            Field(description="Optional comment to add when executing the transition."),
        ] = None,
        fields: Annotated[
            dict[str, str | int | list[str]] | None,
            Field(
                description="Optional dictionary of additional fields to set during the transition. "
                "Common fields include 'resolution' (e.g., 'fixed', 'wontFix') for closing issues, "
                "'assignee' for reassigning, etc."
            ),
        ] = None,
    ) -> list[IssueTransition]:
        check_issue_access(settings, issue_id, write=True)

        return (
            await ctx.request_context.lifespan_context.issues.issue_execute_transition(
                issue_id,
                transition_id,
                comment=comment,
                fields=fields,
                auth=auth,
            )
        )

    @mcp.tool(
        title="Close Issue",
        description="Close a Yandex Tracker issue with a resolution: finds a "
        "transition to a 'done' status and executes it. The resolution has to be one "
        "the issue's type allows - read the type with `issue_get`, then call "
        "`queue_get_metadata` with expand=['issueTypesConfig'] for the resolutions of "
        "that type. Returns the transitions available in the new (closed) status.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_close(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        resolution_id: Annotated[
            str,
            Field(
                description="The resolution ID to set when closing the issue. "
                "Must be one of the IDs returned by get_resolutions tool (e.g., 'fixed', 'wontFix', 'duplicate')."
            ),
        ],
        fields: Annotated[
            dict[str, str | int | list[str]] | None,
            Field(
                description="Optional dictionary of additional fields to set during the transition "
                "(e.g. 'assignee' for reassigning). Do NOT set 'resolution' here - use the dedicated "
                "resolution_id parameter instead."
            ),
        ] = None,
        comment: Annotated[
            str | None,
            Field(description="Optional comment to add when closing the issue."),
        ] = None,
    ) -> list[IssueTransition]:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_close(
            issue_id,
            resolution_id,
            comment=comment,
            fields=fields,
            auth=auth,
        )

    @mcp.tool(
        title="Create Issue",
        description="Create an issue (in russian - 'задача') in a Yandex Tracker "
        "queue. There is no template argument: read a template with "
        "`issue_templates_get_all` and copy its `fieldTemplates` values into these "
        "arguments field by field. The returned `version` goes stale at once, as queue "
        "triggers bump it - re-read it with `issue_get`.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_create(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        queue: Annotated[
            str,
            Field(description="Queue key where to create the issue (e.g., 'MYQUEUE')"),
        ],
        summary: Annotated[str, Field(description="Issue title/summary")],
        type: Annotated[
            IssueTypeRef | str | int | None,
            Field(
                description="Issue type: an object with 'id' (type ID) and/or 'key' "
                "(e.g., 'bug', 'task'), or the bare key/ID (from get_issue_types tool)."
            ),
        ] = None,
        description: Annotated[
            str | None, Field(description="Issue description (use markdown formatting)")
        ] = None,
        markup_type: MarkupTypeParam = "md",
        assignee: Annotated[
            str | int | None, Field(description="Assignee login or UID")
        ] = None,
        priority: Annotated[
            IssuePriorityRef | str | int | None,
            Field(
                description="Issue priority: an object with 'id' (priority ID) and/or 'key' "
                "(e.g., 'critical', 'normal'), or the bare key/ID (from get_priorities tool)."
            ),
        ] = None,
        parent: IssueParentParam = None,
        sprint: IssueSprintParam = None,
        followers: IssueFollowersParam = None,
        components: IssueComponentsParam = None,
        tags: IssueTagsParam = None,
        deadline: IssueDeadlineParam = None,
        project: IssueProjectParam = None,
        attachment_ids: TemporaryAttachmentIDs = None,
        fields: Annotated[
            dict[str, Any] | None,
            Field(
                description="Additional fields to set, for those without a dedicated "
                "parameter above. Field ids come from `queue_get_fields` "
                "(schema.required=true marks the mandatory ones) or "
                "`get_global_fields`, which also lists system fields such as `parent` "
                "or `estimation` that the queue listing may omit. Keys are Tracker's "
                "own camelCase ids, e.g. 'storyPoints'. An entry here overrides the "
                "dedicated parameter of the same name. Values are sent as-is: "
                "reference fields want numeric IDs as numbers or {'id': ...} objects, "
                "since a bare string may be read as a name."
            ),
        ] = None,
    ) -> Issue:
        app = ctx.request_context.lifespan_context
        if queue_checks_needed(settings, write=True):
            # Remove the override once consumed so the checked key is also the wire value.
            fields = fields.copy() if fields is not None else None
            reference = fields.pop("queue", queue) if fields is not None else queue
            queue = await checked_create_queue(settings, reference, app.queues, auth)
        return await app.issues.issue_create(
            queue=queue,
            summary=summary,
            type=type,
            description=description,
            markup_type=markup_type,
            assignee=assignee,
            priority=priority,
            parent=parent,
            sprint=sprint,
            followers=followers,
            components=components,
            tags=tags,
            deadline=deadline,
            project=project,
            auth=auth,
            attachment_ids=attachment_ids,
            fields=fields,
        )

    @mcp.tool(
        title="Update Issue",
        description="Update an existing Yandex Tracker issue. Only the parameters you "
        "pass change; the rest stay as they are. Use `queue_get_fields` to discover "
        "the queue's fields. `version` is optional optimistic locking - pass one read "
        "moments earlier with `issue_get`, never the one `issue_create` returned, "
        "since triggers bump it right after creation.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_update(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        summary: Annotated[
            str | None,
            Field(description="New issue title/summary"),
        ] = None,
        description: Annotated[
            str | None,
            Field(description="New issue description (use markdown formatting)"),
        ] = None,
        markup_type: MarkupTypeParam = "md",
        parent: IssueParentParam = None,
        sprint: IssueSprintParam = None,
        type: Annotated[
            IssueTypeRef | str | int | None,
            Field(
                description="Issue type. Object with 'id' (type ID) and/or 'key' (type key like 'bug', 'task'), "
                "or the bare key/ID. "
                "Use `queue_get_metadata` tool with expand=['issueTypesConfig'] to get available issue types in this queue."
            ),
        ] = None,
        priority: Annotated[
            IssuePriorityRef | str | int | None,
            Field(
                description="Issue priority. Object with 'id' (priority ID) and/or 'key' "
                "(priority key like 'critical', 'normal'), or the bare key/ID. "
                "Use get_priorities to find available priorities."
            ),
        ] = None,
        assignee: Annotated[
            str | int | None,
            Field(description="New assignee login or UID"),
        ] = None,
        followers: IssueFollowersUpdateParam = None,
        components: IssueComponentsUpdateParam = None,
        project: IssueProjectParam = None,
        tags: IssueTagsParam = None,
        deadline: IssueDeadlineParam = None,
        version: Annotated[
            int | None,
            Field(
                description="Issue version for optimistic locking: the change lands "
                "only if this is the issue's current version, otherwise the call fails "
                "with an editing conflict. Read it with `issue_get` right before "
                "updating, or omit it to update whatever the latest version is. The "
                "version `issue_create` returned is not safe here - triggers bump it "
                "right after creation."
            ),
        ] = None,
        fields: Annotated[
            dict[str, Any] | None,
            Field(
                description="Additional fields to update, for those without a "
                "dedicated parameter above. Field ids come from `queue_get_fields` or "
                "`get_global_fields`, which also lists system fields such as `parent` "
                "or `estimation` that the queue listing may omit. Keys are Tracker's "
                "own camelCase ids, e.g. 'storyPoints'. An entry here overrides the "
                "dedicated parameter of the same name, which is how a field is "
                "cleared: pass null (e.g. {'assignee': null}), since a dedicated "
                "parameter left unset is simply not sent. Values are sent as-is: "
                "reference fields want numeric IDs as numbers or {'id': ...} objects, "
                "since a bare string may be read as a name."
            ),
        ] = None,
    ) -> Issue:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_update(
            issue_id,
            summary=summary,
            description=description,
            markup_type=markup_type,
            parent=parent,
            sprint=sprint,
            type=type,
            priority=priority,
            assignee=assignee,
            followers=followers,
            components=components,
            project=project,
            tags=tags,
            deadline=deadline,
            version=version,
            auth=auth,
            fields=fields,
        )

    @mcp.tool(
        title="Add Worklog",
        description="Add a worklog entry (log spent time) to a Yandex Tracker issue",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_add_worklog(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        duration: Annotated[
            str,
            Field(
                description="Time spent in ISO-8601 duration format (e.g., 'PT1H30M').",
            ),
        ],
        comment: Annotated[
            str | None,
            Field(description="Optional comment to add to the worklog entry."),
        ] = None,
        start: Annotated[
            datetime.datetime | None,
            Field(
                description="Optional start datetime for the worklog. "
                "If timezone is not provided, UTC is assumed."
            ),
        ] = None,
    ) -> Worklog:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_add_worklog(
            issue_id,
            duration=duration,
            comment=comment,
            start=start,
            auth=auth,
        )

    @mcp.tool(
        title="Update Worklog",
        description="Update a worklog entry (spent time record) in a Yandex Tracker issue",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_update_worklog(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        worklog_id: Annotated[
            int,
            Field(description="Worklog entry ID (integer)."),
        ],
        duration: Annotated[
            str | None,
            Field(
                description="New time spent in ISO-8601 duration format (e.g., 'PT1H30M').",
            ),
        ] = None,
        comment: Annotated[
            str | None,
            Field(description="New comment for the worklog entry."),
        ] = None,
        start: Annotated[
            datetime.datetime | None,
            Field(
                description="New start datetime for the worklog. "
                "If timezone is not provided, UTC is assumed."
            ),
        ] = None,
    ) -> Worklog:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_update_worklog(
            issue_id,
            worklog_id,
            duration=duration,
            comment=comment,
            start=start,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Worklog",
        description="Delete a worklog entry (spent time record) from a Yandex Tracker issue",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_delete_worklog(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        worklog_id: Annotated[
            int,
            Field(description="Worklog entry ID (integer)."),
        ],
    ) -> None:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_delete_worklog(
            issue_id,
            worklog_id,
            auth=auth,
        )

    @mcp.tool(
        title="Add Issue Comment",
        description="Add a comment to a Yandex Tracker issue. There is no "
        "`template_id` parameter: check `comment_templates_get_all` (with `queue` set) "
        "first and copy the template's `template` text into `text` and its summonees "
        "into the parameters below. To mention or call people so they get notified, "
        "use `summonees` - '@login' in the text notifies nobody.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_add_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        text: Annotated[
            str,
            Field(description="Comment text (markdown supported by Tracker)."),
        ],
        summonees: Annotated[
            list[str] | None,
            Field(
                description="Users to summon (logins or IDs): they are invited to the "
                "discussion and notified. This is the API way to 'mention/call' "
                "someone in a Yandex Tracker comment."
            ),
        ] = None,
        maillist_summonees: Annotated[
            list[str] | None,
            Field(
                description="Optional list of mailing lists to summon (emails). "
                "Example: ['team@example.com']."
            ),
        ] = None,
        markup_type: Annotated[
            str | None,
            Field(
                description="Optional markup type for comment text. Use 'md' for YFM (markdown)."
            ),
        ] = None,
        is_add_to_followers: Annotated[
            bool,
            Field(
                description="Whether to add the comment author to issue followers. Default: true."
            ),
        ] = True,
        attachment_ids: TemporaryAttachmentIDs = None,
    ) -> IssueComment:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_add_comment(
            issue_id,
            text=text,
            attachment_ids=attachment_ids,
            summonees=summonees,
            maillist_summonees=maillist_summonees,
            markup_type=markup_type,
            is_add_to_followers=is_add_to_followers,
            auth=auth,
        )

    @mcp.tool(
        title="Update Issue Comment",
        description="Update an existing comment in a Yandex Tracker issue. To mention "
        "or call people, use `summonees`, not '@login' in the text.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_update_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        comment_id: Annotated[
            int,
            Field(description="Comment ID (integer)."),
        ],
        text: Annotated[
            str,
            Field(description="New comment text (markdown supported by Tracker)."),
        ],
        summonees: Annotated[
            list[str] | None,
            Field(
                description="Users to summon (logins or IDs): they are invited to the "
                "discussion and notified. This is the API way to 'mention/call' "
                "someone in a Yandex Tracker comment."
            ),
        ] = None,
        maillist_summonees: Annotated[
            list[str] | None,
            Field(
                description="Optional list of mailing lists to summon (emails). "
                "Example: ['team@example.com']."
            ),
        ] = None,
        markup_type: Annotated[
            str | None,
            Field(
                description="Optional markup type for comment text. Use 'md' for YFM (markdown)."
            ),
        ] = None,
        attachment_ids: TemporaryAttachmentIDs = None,
    ) -> IssueComment:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_update_comment(
            issue_id,
            comment_id,
            text=text,
            attachment_ids=attachment_ids,
            summonees=summonees,
            maillist_summonees=maillist_summonees,
            markup_type=markup_type,
            auth=auth,
        )

    @mcp.tool(
        title="Move Issue to Another Queue",
        description="Move a Yandex Tracker issue to a different queue. "
        "The issue will receive a new key in the target queue (e.g., TASKS-1 → NEWQUEUE-42). "
        "Returns the updated issue with its new key and queue.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_move(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        queue: Annotated[
            str,
            Field(description="Target queue key (e.g., 'MYQUEUE')"),
        ],
        options: Annotated[
            ElicitationResult[IssueMoveOptions],
            Resolve(_move_options_resolver(settings)),
        ],
        notify: Annotated[
            bool,
            Field(
                description="Whether users referenced in the issue's fields are notified "
                "of the change."
            ),
        ] = True,
        notify_author: Annotated[
            bool,
            Field(description="Whether the issue author is notified of the change."),
        ] = False,
        move_all_fields: Annotated[
            bool,
            Field(
                description="Whether to carry over the issue's versions, components and "
                "projects when matching ones exist in the target queue. When false, those "
                "fields are cleared."
            ),
        ] = False,
        initial_status: Annotated[
            bool,
            Field(
                description="Whether to reset the issue status to the initial value. "
                "Set this to true when moving to a queue with a different workflow. "
            ),
        ] = False,
    ) -> Issue:
        check_issue_access(settings, issue_id, write=True)
        check_queue_access(settings, queue, write=True)

        # `options` is resolved before the body runs: either the values the user
        # confirmed through elicitation, or the ones passed by the caller when the
        # client cannot be asked (see `_move_options_resolver`).
        if not isinstance(options, AcceptedElicitation):
            raise TrackerError(
                f"Move of issue `{issue_id}` to queue `{queue}` was cancelled by the user."
            )

        return await ctx.request_context.lifespan_context.issues.issue_move(
            issue_id,
            queue,
            notify=options.data.notify,
            notify_author=options.data.notify_author,
            move_all_fields=options.data.move_all_fields,
            initial_status=options.data.initial_status,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Issue Attachment",
        description="Delete one attachment (вложение) from a Yandex Tracker issue or one of its comments. "
        "Deleting a comment attachment preserves the comment.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def issue_delete_attachment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        attachment_id: AttachmentID,
    ) -> None:
        _check_attachment_write_access(settings, issue_id)
        await ctx.request_context.lifespan_context.issues.issue_delete_attachment(
            issue_id, attachment_id, auth=auth
        )

    @mcp.tool(
        title="Delete Issue Comment",
        description="Delete a comment from a Yandex Tracker issue",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_delete_comment(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        comment_id: Annotated[
            int,
            Field(description="Comment ID (integer)."),
        ],
    ) -> None:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_delete_comment(
            issue_id,
            comment_id,
            auth=auth,
        )

    @mcp.tool(
        title="Add Issue Link",
        description="Create a link between a Yandex Tracker issue and another issue. "
        "`relationship` reads from the current issue: 'depends on' means issue_id "
        "depends on the linked issue, 'is dependent by' is the reverse, 'relates' is a "
        "plain connection.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_add_link(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        relationship: Annotated[
            IssueLinkRelationship,
            Field(
                description="Link type describing how the current issue (issue_id) "
                "relates to the linked issue. 'is epic of'/'has epic' apply only to "
                "Epic-type issues."
            ),
        ],
        issue: Annotated[
            str,
            Field(description="ID or key of the issue to link to, e.g. 'TEST-123'."),
        ],
    ) -> IssueLink:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_add_link(
            issue_id,
            relationship=relationship,
            issue=issue,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Issue Link",
        description="Delete a link between a Yandex Tracker issue and another issue. "
        "Use issue_get_links to retrieve the link IDs for an issue.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_delete_link(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        link_id: Annotated[
            int,
            Field(description="Link ID (integer) as returned by issue_get_links."),
        ],
    ) -> None:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_delete_link(
            issue_id,
            link_id,
            auth=auth,
        )

    @mcp.tool(
        title="Add Issue Checklist Items",
        description="Add one or more items to the checklist of a Yandex Tracker issue. "
        "The checklist is created if the issue does not have one yet, and items are "
        "appended in the order given. Returns the issue's checklist after the items "
        "were added.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_add_checklist_items(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        items: IssueChecklistItemsParam,
    ) -> list[ChecklistItem]:
        check_issue_access(settings, issue_id, write=True)

        return (
            await ctx.request_context.lifespan_context.issues.issue_add_checklist_items(
                issue_id,
                items=items,
                auth=auth,
            )
        )

    @mcp.tool(
        title="Update Issue Checklist Item",
        description="Update one checklist item of a Yandex Tracker issue - to check it "
        "off, rename it, or set an assignee or a deadline. Only the fields you pass "
        "change, and null leaves a field as it is: use `clear_assignee` / "
        "`clear_deadline` to remove a value. Item ids come from `issue_get_checklist`. "
        "Returns the whole checklist.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_update_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        checklist_item_id: IssueChecklistItemIDParam,
        text: IssueChecklistItemTextParam = None,
        checked: IssueChecklistItemCheckedParam = None,
        assignee: IssueChecklistItemAssigneeParam = None,
        deadline: IssueChecklistItemDeadlineParam = None,
        clear_assignee: IssueChecklistItemClearAssigneeParam = False,
        clear_deadline: IssueChecklistItemClearDeadlineParam = False,
    ) -> list[ChecklistItem]:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_update_checklist_item(
            issue_id,
            checklist_item_id,
            text=text,
            checked=checked,
            assignee=assignee,
            deadline=deadline,
            clear_assignee=clear_assignee,
            clear_deadline=clear_deadline,
            auth=auth,
        )

    @mcp.tool(
        title="Delete Issue Checklist Item",
        description="Delete a single item from the checklist of a Yandex Tracker issue. "
        "Use issue_get_checklist to get the item IDs. Returns the issue's checklist "
        "after the deletion.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    async def issue_delete_checklist_item(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        checklist_item_id: IssueChecklistItemIDParam,
    ) -> list[ChecklistItem]:
        check_issue_access(settings, issue_id, write=True)

        return await ctx.request_context.lifespan_context.issues.issue_delete_checklist_item(
            issue_id,
            checklist_item_id,
            auth=auth,
        )


class DownloadedIssueAttachment(BaseModel):
    issue_id: str
    attachment_id: str
    file_path: str = Field(
        description="File path relative to the local attachment directory."
    )
    original_name: str
    mime_type: str
    size: int


def register_issue_file_upload_tools(
    settings: Settings, mcp: MCPServer[AppContext], attachments_dir: Path
) -> None:
    """Register local file upload on a writable, opted-in stdio server."""

    @mcp.tool(
        title="Attach Local File to Issue",
        description="Upload a named local file to an existing Yandex Tracker issue "
        "(загрузить файл, прикрепить вложение) and return its attachment ID. "
        "Pass the filename directly (requires TRACKER_ATTACHMENT_UPLOAD_ENABLED). To show an image in a description, "
        "embed `![name](/ajax/v2/attachments/<id>?inline=true)`.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_add_attachment_local(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        file_path: LocalAttachmentPath,
        filename: LocalAttachmentFilename = None,
    ) -> IssueAttachment:
        _check_attachment_write_access(settings, issue_id)
        async with open_attachment(
            attachments_dir,
            file_path,
            filename,
            progress=AttachmentProgress(ctx.report_progress),
        ) as (
            name,
            content,
        ):
            return (
                await ctx.request_context.lifespan_context.issues.issue_add_attachment(
                    issue_id,
                    content=content,
                    filename=name,
                    auth=auth,
                )
            )


def register_issue_file_download_tools(
    settings: Settings, mcp: MCPServer[AppContext], attachments_dir: Path
) -> None:
    @mcp.tool(
        title="Save Issue Attachment Locally",
        description="Save a Yandex Tracker issue attachment (вложение задачи) to the "
        "local attachment directory and return its relative path. Requires "
        "TRACKER_ATTACHMENT_DOWNLOAD_ENABLED and refuses files over "
        "TRACKER_ATTACHMENT_DOWNLOAD_MAX_BYTES.",
        annotations=ToolAnnotations(read_only_hint=False),
    )
    async def issue_download_attachment_local(
        ctx: Context[AppContext],
        auth: YandexAuthDependency,
        issue_id: IssueID,
        attachment_id: AttachmentID,
    ) -> DownloadedIssueAttachment:
        validate_attachment_issue_key(issue_id)
        # This reads Tracker and writes only to the local directory.
        check_issue_access(settings, issue_id)
        app = ctx.request_context.lifespan_context

        async with app.issues.issue_open_attachment(
            issue_id,
            attachment_id,
            max_bytes=settings.tracker_attachment_download_max_bytes,
            timeout=settings.tracker_attachment_download_timeout,
            auth=auth,
        ) as download:
            file_path, size = await save_attachment(
                attachments_dir,
                download.metadata.name,
                download.chunks,
                progress=AttachmentProgress(ctx.report_progress),
            )

        return DownloadedIssueAttachment(
            issue_id=issue_id,
            attachment_id=attachment_id,
            file_path=file_path,
            original_name=download.metadata.name,
            mime_type=download.mime_type,
            size=size,
        )
