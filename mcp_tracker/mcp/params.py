import datetime
from typing import Annotated, Any, get_args

from pydantic import Field

from mcp_tracker.tracker.proto.types.entities import (
    DEFAULT_ENTITY_FIELDS,
    GoalFieldsEnum,
    GoalLinkRelationship,
    GoalStatus,
    PortfolioFieldsEnum,
    ProjectFieldsEnum,
    ProjectPortfolioLinkRelationship,
    ProjectPortfolioStatus,
)
from mcp_tracker.tracker.proto.types.inputs import (
    ChecklistItemDeadlineInput,
    ChecklistItemInput,
    EntityChecklistItemUpdateInput,
    EntityParentEntityInput,
    GoalLinkInput,
    IssueComponentRef,
    IssueFollowerRef,
    IssueParentRef,
    IssueProjectRef,
    IssueSprintRef,
    ProjectPortfolioLinkInput,
)

PageParam = Annotated[
    int,
    Field(
        description="Page number to return, default is 1",
        ge=1,
    ),
]

PageOrAllParam = Annotated[
    int | None,
    Field(
        description="Page number to return, default is None which means to retrieve all pages. "
        "Specify page number to retrieve a specific page when context limit is reached.",
        ge=1,
    ),
]

PerPageParam = Annotated[
    int,
    Field(
        description="The number of items per page. May be decreased if results exceed context window. "
        "If there is a change in per_page argument - retrieval must be started over with page = 1, "
        "as the paging could have changed.",
        ge=1,
    ),
]

CursorPerPageParam = Annotated[
    int,
    Field(
        description="The number of items per page for cursor-paginated endpoints. "
        "May be decreased if results exceed the context window.",
        ge=1,
    ),
]

AttachmentID = Annotated[
    str,
    Field(
        description="Attachment ID returned by the owning resource’s attachment list or comments."
    ),
]

TemporaryAttachmentIDs = Annotated[
    list[str] | None,
    Field(
        description="Single-use IDs from attachment_add_temporary_local. "
        "Omit if no files are being attached.",
    ),
]

LocalAttachmentPath = Annotated[
    str,
    Field(
        description="Pass the supplied filename or relative subpath as-is. The server opens "
        "the regular file in its configured attachment directory. For a file named "
        "2.txt at the top level, pass 2.txt.",
        examples=["2.txt", "screenshots/login.png"],
    ),
]

LocalAttachmentFilename = Annotated[
    str | None,
    Field(
        description="Name to store the attachment under. Defaults to the file's own name."
    ),
]

IssueID = Annotated[
    str,
    Field(description="Issue ID in the format '<project>-<id>', like 'SOMEPROJECT-1'"),
]

QueueID = Annotated[
    str,
    Field(
        description="Queue (Project ID) to search in, like 'SOMEPROJECT'",
    ),
]

QueueIDFilter = Annotated[
    str | None,
    Field(
        description="Optional queue (Project ID) to scope the result to, like 'SOMEPROJECT'. "
        "Templates that are not bound to any queue are usable everywhere and are returned as well.",
    ),
]

IssueTemplateID = Annotated[
    str,
    Field(
        description="Issue template identifier, as returned by the `issue_templates_get_all` tool",
    ),
]

CommentTemplateID = Annotated[
    str,
    Field(
        description="Comment template identifier, as returned by the `comment_templates_get_all` tool",
    ),
]

# Write parameters shared by issue_create and issue_update. The update tool
# replaces list-valued fields instead of adding to them, so its variants append
# that clause to the same base description rather than restating it.
MarkupTypeParam = Annotated[
    str,
    Field(
        description="Markup type for description text. Use 'md' for YFM (markdown) markup."
    ),
]

_PARENT_DESCRIPTION = (
    "Parent issue reference. Object with 'id' (parent issue ID) "
    "and/or 'key' (parent issue key like 'QUEUE-123'); when both are given Tracker "
    "resolves by 'id'"
)

IssueParentParam = Annotated[
    IssueParentRef | str | None,
    Field(description=f"{_PARENT_DESCRIPTION}, or the bare key."),
]

IssueSprintParam = Annotated[
    list[IssueSprintRef] | None,
    Field(
        description="Sprint assignments. Array of objects, each with 'id' field "
        "containing the sprint ID (integer)."
    ),
]

IssueProjectParam = Annotated[
    IssueProjectRef | None,
    Field(
        description="Project assignment. Object with 'primary' (int, main project shortId) "
        "and optional 'secondary' (list of ints, additional project shortIds)."
    ),
]

IssueTagsParam = Annotated[
    list[str] | None,
    Field(description="Issue tags as array of strings."),
]

IssueDeadlineParam = Annotated[
    datetime.date | None,
    Field(description="Issue deadline as a date (YYYY-MM-DD)."),
]

_FOLLOWERS_DESCRIPTION = (
    "Issue followers/watchers. Array of objects, each with an 'id' field "
    "holding the user ID (uid) or login."
)

IssueFollowersParam = Annotated[
    list[IssueFollowerRef] | None,
    Field(description=_FOLLOWERS_DESCRIPTION),
]

IssueFollowersUpdateParam = Annotated[
    list[IssueFollowerRef] | None,
    Field(description=f"{_FOLLOWERS_DESCRIPTION} Replaces the current follower list."),
]

_COMPONENTS_DESCRIPTION = (
    "Queue components. Array of objects with either 'id' (numeric component ID, "
    "from queue_get_components or queue_get_metadata with expand=['components']) "
    "or 'name' (component name). Tracker resolves numbers as IDs and strings as "
    "names, so the object form is required to avoid a 422 on a numeric-looking name."
)

IssueComponentsParam = Annotated[
    list[IssueComponentRef] | None,
    Field(description=_COMPONENTS_DESCRIPTION),
]

IssueComponentsUpdateParam = Annotated[
    list[IssueComponentRef] | None,
    Field(
        description=f"{_COMPONENTS_DESCRIPTION} Replaces the current component list."
    ),
]

IssueIDs = Annotated[
    list[str],
    Field(
        description="Multiple Issue IDs. Each issue id is in the format '<project>-<id>', like 'SOMEPROJECT-1'"
    ),
]

UserID = Annotated[
    str,
    Field(
        description="User identifier - can be user login (e.g., 'john.doe') or user UID (e.g., '12345')"
    ),
]

EntityID = Annotated[
    str,
    Field(description="Entity id or shortId"),
]


def entity_fields_description(default_fields: list[str]) -> str:
    """Shared wording for per-entity `fields` params (project/portfolio/goal).

    Kept as a function (not a constant) so each entity tool can plug in its
    own default field list while using identical phrasing everywhere.
    """
    return f"Fields to return. Defaults to {default_fields}."


ProjectFieldsParam = Annotated[
    list[ProjectFieldsEnum] | None,
    Field(description=entity_fields_description(DEFAULT_ENTITY_FIELDS["project"])),
]

PortfolioFieldsParam = Annotated[
    list[PortfolioFieldsEnum] | None,
    Field(description=entity_fields_description(DEFAULT_ENTITY_FIELDS["portfolio"])),
]

GoalFieldsParam = Annotated[
    list[GoalFieldsEnum] | None,
    Field(description=entity_fields_description(DEFAULT_ENTITY_FIELDS["goal"])),
]


EntityInputParam = Annotated[
    str | None,
    Field(description="Substring to search for in the entity name (summary)"),
]


def entity_filter_description(status_values: tuple[str, ...]) -> str:
    """Shared wording for per-entity `filter` params (project/portfolio/goal).

    Takes the entity type's own `entityStatus` literal values so the description
    can enumerate the actually-valid values instead of a generic example.
    """
    return (
        "Exact-match field criteria to filter entities by, e.g. {'entityStatus': 'in_progress'}. "
        f"Valid 'entityStatus' values for this entity type: {', '.join(status_values)}. "
        "Other common keys: 'tags', 'lead', 'author'. A value may be a single string or a list of "
        "strings (matches any of them). Omitting this returns all entities, unfiltered."
    )


EntityFilterParam = Annotated[
    dict[str, str | list[str]] | None,
    Field(description=entity_filter_description(get_args(ProjectPortfolioStatus))),
]

GoalFilterParam = Annotated[
    dict[str, str | list[str]] | None,
    Field(description=entity_filter_description(get_args(GoalStatus))),
]

EntityOrderByParam = Annotated[
    str | None,
    Field(description="Field to sort results by"),
]

EntityOrderAscParam = Annotated[
    bool | None,
    Field(description="Sort order: True for ascending, False for descending"),
]

EntityRootOnlyParam = Annotated[
    bool | None,
    Field(
        description="When True, only return entities that are not nested under a parent entity"
    ),
]

EntitySummaryParam = Annotated[
    str | None,
    Field(description="Entity name/title"),
]

EntitySummaryRequiredParam = Annotated[
    str,
    Field(description="Entity name/title (required)"),
]

ProjectPortfolioStatusParam = Annotated[
    ProjectPortfolioStatus | None,
    Field(
        description=f"Entity status. One of: {', '.join(get_args(ProjectPortfolioStatus))}. "
        "Omitting this leaves the status unset/unchanged."
    ),
]

GoalStatusParam = Annotated[
    GoalStatus | None,
    Field(
        description=f"Goal status. One of: {', '.join(get_args(GoalStatus))}. "
        "Omitting this leaves the status unset/unchanged."
    ),
]

_CANNOT_CLEAR_NOTE = (
    " Omitting it leaves the current value unchanged; null does not clear it."
)

EntityDescriptionParam = Annotated[
    str | None,
    Field(description="Entity description." + _CANNOT_CLEAR_NOTE),
]

EntityLeadParam = Annotated[
    str | None,
    Field(description="User ID or login of the entity lead." + _CANNOT_CLEAR_NOTE),
]

EntityTeamUsersParam = Annotated[
    list[str] | None,
    Field(description="User IDs or logins of team members"),
]

EntityClientsParam = Annotated[
    list[str] | None,
    Field(description="User IDs or logins of customers"),
]

EntityFollowersParam = Annotated[
    list[str] | None,
    Field(description="User IDs or logins of followers"),
]

EntityStartParam = Annotated[
    datetime.date | datetime.datetime | None,
    Field(description="Start date or date/time"),
]

EntityEndParam = Annotated[
    datetime.date | datetime.datetime | None,
    Field(description="Deadline date or date/time"),
]

EntityTagsParam = Annotated[
    list[str] | None,
    Field(description="Tags"),
]

EntityParentEntityParam = Annotated[
    EntityParentEntityInput | None,
    Field(
        description="Containment: `primary` is the containing portfolio id (for a goal, "
        "the parent goal), `secondary` additional portfolio ids (projects/portfolios only)."
        + _CANNOT_CLEAR_NOTE
    ),
]

# The rest of how links behave is in the server instructions, but these two rules
# are kept here: a caller that does not know them gets an error, and a client is
# free to ignore `instructions` while it always sees a tool's own schema.
_LINKS_DESCRIPTION = (
    "Links to ADD, e.g. [{{'relationship': '{example_relationship}', 'entity': "
    "'<other entity id>'}}]. Valid: {relationships}. {target_rules} "
    "Never re-send an existing link - that errors; on update `links` also needs "
    "another field change or a `comment` in the same call."
)

# The target's entity type matters on top of the relationship name, and the API
# only answers 422 when the combination is wrong. Verified against the live API.
_PROJECT_PORTFOLIO_LINK_TARGETS = (
    "'works towards' must target a goal, the others a project or portfolio "
    "(a wrong target answers 422)."
)
_GOAL_LINK_TARGETS = (
    "'is supported by' must target a project or portfolio, the others a goal "
    "(a wrong target answers 422)."
)

ProjectPortfolioLinksParam = Annotated[
    list[ProjectPortfolioLinkInput] | None,
    Field(
        description=_LINKS_DESCRIPTION.format(
            relationships=", ".join(
                f"'{value}'" for value in get_args(ProjectPortfolioLinkRelationship)
            ),
            target_rules=_PROJECT_PORTFOLIO_LINK_TARGETS,
            example_relationship=get_args(ProjectPortfolioLinkRelationship)[0],
        )
    ),
]

GoalLinksParam = Annotated[
    list[GoalLinkInput] | None,
    Field(
        description=_LINKS_DESCRIPTION.format(
            relationships=", ".join(
                f"'{value}'" for value in get_args(GoalLinkRelationship)
            ),
            target_rules=_GOAL_LINK_TARGETS,
            example_relationship=get_args(GoalLinkRelationship)[0],
        )
    ),
]

EntityCommentParam = Annotated[
    str | None,
    Field(description="Optional comment describing the update"),
]

EntityVersionParam = Annotated[
    int | None,
    Field(
        description="Expected current version of the entity, for optimistic concurrency control. "
        "If provided and stale, the update is rejected."
    ),
]

EntityWithBoardParam = Annotated[
    bool,
    Field(description="Whether to also delete the board associated with the entity"),
]

EntityTeamAccessParam = Annotated[
    bool | None,
    Field(description="Whether access is limited to entity participants"),
]


CommentsCursorParam = Annotated[
    str | None,
    Field(
        description="Cursor for the next page of comments: the 'next_cursor' value returned "
        "by the previous call. Leave empty for the first page.",
    ),
]


EntityCommentIDParam = Annotated[
    int,
    Field(
        description="Comment ID (integer), as returned in the `id` field by "
        "*_get_comments or *_add_comment, e.g. 12345."
    ),
]

EntityCommentTextParam = Annotated[
    str,
    Field(
        description="Comment text (Markdown/YFM supported). "
        "Example: 'Looks good, approving the plan.'"
    ),
]

EntityCommentSummoneesParam = Annotated[
    list[str] | None,
    Field(
        description="Optional list of user logins or IDs to summon into the discussion "
        "so they get notified. Example: ['i.ivanov', 'j.doe']. "
        "IMPORTANT: do NOT rely on '@login' inside the comment text for this — use this "
        "parameter instead."
    ),
]

EntityCommentMaillistSummoneesParam = Annotated[
    list[str] | None,
    Field(
        description="Optional list of mailing list emails to summon. "
        "Example: ['team@example.com']."
    ),
]


EntityChecklistItemIDParam = Annotated[
    str,
    Field(
        description="Checklist item ID, as returned in the `id` field of an item under "
        "`fields.checklistItems`. Example: '5f8b2c1e4c3a2d001a7e9b1c'."
    ),
]

EntityChecklistItemTextParam = Annotated[
    str,
    Field(
        description="Checklist item text (Markdown/YFM supported). "
        "Example: 'Get sign-off from legal.'"
    ),
]

EntityChecklistItemTextOptionalParam = Annotated[
    str | None,
    Field(
        description="New checklist item text (Markdown/YFM supported). Omit to leave "
        "unchanged. Example: 'Get sign-off from legal.'"
    ),
]

EntityChecklistItemCheckedParam = Annotated[
    bool | None,
    Field(description="Whether the checklist item is checked off. Example: true"),
]

EntityChecklistItemAssigneeParam = Annotated[
    str | None,
    Field(
        description="User ID or login to assign the checklist item to. Example: 'i.ivanov'"
    ),
]

EntityChecklistItemDeadlineParam = Annotated[
    dict[str, Any] | None,
    Field(
        description="Deadline for the checklist item. Example: "
        "{'date': '2026-08-20T00:00:00.000+0000', 'deadlineType': 'date'}."
    ),
]

EntityChecklistItemBeforeParam = Annotated[
    str,
    Field(
        description="ID of the checklist item to move this item before (i.e. this item "
        "will be placed immediately above it). Example: '5f8b2c1e4c3a2d001a7e9b1c'."
    ),
]

EntityChecklistItemsParam = Annotated[
    list[EntityChecklistItemUpdateInput],
    Field(
        description="Edits to the entity's EXISTING checklist items. Each item needs "
        "`id` and `text` and may add `checked`, `assignee`, `deadline`. Only the "
        "listed items change, and a field left out of a listed item keeps its current "
        "value. An `id` the entity does not have is rejected. Items cannot be added or "
        "removed here - use *_add_checklist_item / *_delete_checklist_item. Example: "
        "[{'id': '5f8b2c1e4c3a2d001a7e9b1c', 'text': 'Get sign-off', 'checked': "
        "false}]."
    ),
]

BoardQueueFilter = Annotated[
    str | None,
    Field(
        description="Optional queue key (Project ID) to scope the boards to, like "
        "'SOMEPROJECT'. A board has no queue field - it is matched by the queue in its "
        "own auto-filter, so boards whose filter names no queue are left out when this "
        "is set.",
    ),
]

BoardCursorParam = Annotated[
    int | None,
    Field(
        description="Cursor for the next page: the `next_cursor` value returned by "
        "the previous call, which is the id of the last board it returned. Leave "
        "empty for the first page.",
        ge=1,
    ),
]

BoardID = Annotated[
    int,
    Field(
        description="Agile board identifier, as returned by the `boards_get_all` tool"
    ),
]

# Component parameters, shared by component_create and component_update: a
# create/update pair takes the same types with the same wording.
ComponentID = Annotated[
    int,
    Field(
        description="Component identifier (numeric), as returned by "
        "`queue_get_components` or in an issue's `components` field"
    ),
]

ComponentNameParam = Annotated[
    str,
    Field(description="Component name, e.g. 'Backend' or 'Billing'."),
]

ComponentNameOptionalParam = Annotated[
    str | None,
    Field(
        description="Component name, e.g. 'Backend' or 'Billing'. Omit to leave it "
        "unchanged."
    ),
]

ComponentDescriptionParam = Annotated[
    str | None,
    Field(
        description="Component description. Omitting it leaves it unset or, on "
        "update, unchanged; on update, an empty string clears it."
    ),
]

ComponentLeadParam = Annotated[
    str | None,
    Field(
        description="Login or uid of the user responsible for the component, e.g. "
        "'i.ivanov' or the `id` a component read returns in `lead`. Omitting it "
        "leaves it unset or, on update, unchanged; on update, `clear_lead` "
        "removes the current one."
    ),
]

ComponentClearLeadParam = Annotated[
    bool,
    Field(
        description="Remove the component's lead. Cannot be combined with `lead`. "
        "Example: true"
    ),
]

ComponentAssignAutoParam = Annotated[
    bool | None,
    Field(
        description="Whether new issues with this component get its lead as "
        "assignee automatically. Defaults to false on create; omitting it on "
        "update leaves it unchanged."
    ),
]

ComponentVersionParam = Annotated[
    int | None,
    Field(
        description="Component version for optimistic locking, as read by "
        "`component_get` / `queue_get_components`: the change lands only if this "
        "is still the current version, otherwise the call fails with an editing "
        "conflict. Omit to update the current version."
    ),
]


IssueChecklistItemIDParam = Annotated[
    str,
    Field(
        description="Checklist item ID, as returned in the `id` field of an item by "
        "issue_get_checklist. Example: '5f8b2c1e4c3a2d001a7e9b1c'."
    ),
]

IssueChecklistItemsParam = Annotated[
    list[ChecklistItemInput],
    Field(
        min_length=1,
        description="Checklist items to append, in order. "
        "Example: [{'text': 'Get sign-off from legal'}, {'text': 'Deploy', 'checked': false}].",
    ),
]

IssueChecklistItemTextParam = Annotated[
    str | None,
    Field(
        description="New checklist item text (Markdown/YFM supported). Omit to leave the "
        "current text unchanged. Example: 'Get sign-off from legal.'"
    ),
]

IssueChecklistItemCheckedParam = Annotated[
    bool | None,
    Field(
        description="Whether the checklist item is checked off. Omit to leave unchanged. "
        "Example: true"
    ),
]

IssueChecklistItemAssigneeParam = Annotated[
    str | int | None,
    Field(
        description="User login or ID (uid) to assign the checklist item to. Omit to leave "
        "unchanged; pass `clear_assignee` to remove the current one. "
        "Example: 'i.ivanov'"
    ),
]

IssueChecklistItemDeadlineParam = Annotated[
    ChecklistItemDeadlineInput | None,
    Field(
        description="Deadline for the checklist item. Omit to leave unchanged; pass "
        "`clear_deadline` to remove the current one. `deadline_type` "
        "(or `deadlineType`) is 'date' or 'quarter'. Example: "
        "{'date': '2026-08-20T00:00:00', 'deadline_type': 'date'}."
    ),
]

IssueChecklistItemClearAssigneeParam = Annotated[
    bool,
    Field(
        description="Remove the checklist item's assignee. Cannot be combined with "
        "`assignee`. Example: true"
    ),
]

IssueChecklistItemClearDeadlineParam = Annotated[
    bool,
    Field(
        description="Remove the checklist item's deadline. Cannot be combined with "
        "`deadline`. Example: true"
    ),
]


YTQuery = Annotated[
    str,
    Field(
        description=(
            """Search query to filter issues using Yandex Tracker Query.\n"""
            """# General instructions\n"""
            """1. To search by a specific field use the following syntax: `Description: "some issue description"`\n"""
            """2. Multiple fields should be separated by space: `Description: "some issue description" Created: today()`\n"""
            """3. If you need to specify multiple values for the same field - provide them using comma (,), e.g.: `author: "vpupkin","iivanov"`\n"""
            """4. You may specify multiple conditions and combine them using `AND` and `OR` statements, e.g. `<param_1>: "<value_1>" AND <param_2>: "<value_2>"`\n"""
            """5. You may use brackets for complex logical expressions\n"""
            """6. To find issues with exact string matching in the field use this syntax: `Summary: #"Version 2.0"`. If you need to pass special characters - you must escape them using `\\` symbol\n"""
            """7. To find issues that don't contain the specified text use this syntax: `Summary: !"Version 2.0"`. If you need to pass special characters - you must escape them using `\\` symbol\n"""
            """8. If you need to search by local queue field use the following syntax: `<QUEUE>.<LOCAL_FIELD_KEY>: "<value>", where <QUEUE> is a queue key, <LOCAL_FIELD_KEY> is a local field's key from the `queue_get_fields` tool result (call it with `include_local_fields=true`).\n"""
            """9. For dates use the format YYYY-MM-DD.\n"""
            """10. For numerical values you may use comparison operators (>, <, >=, <=): `<param>: ><value>`.\n"""
            """11. To sort the result specify the `Sort By` directive (you may provide ASC or DESC for the sort order): `"Sort By": Created ASC`.\n"""
            """12. For Assignee field and any other field representing a user (such as Author and others) always use username and not name.\n"""
            """# Functions\n"""
            """These functions may be used, for example: `Created: week()` - return issues created on the current week"\n"""
            """* `empty()` - empty value\n"""
            """* `notEmpty()` - not empty value\n"""
            """* `now()` - current time\n"""
            """* `today()` - current date\n"""
            """* `week()` - current week\n"""
            """* `month()` - current month\n"""
            """* `quarter()` - current quarter\n"""
            """* `year()` - current year\n"""
            """* `unresolved()` - there is no resolution\n"""
            """* `me()` - currently logged in user\n"""
            """# Examples\n"""
            """Find issues in a specific queue: `"Queue": "PROJ"`\n"""
            """Find issues by an assignee: `"Assignee": "i.ivanov"`\n"""
            """Find not resolved (open, in progress) issues: `"Resolution": unresolved()`\n"""
            """Find issues in specific status: `"Status": "Открыт", "В работе"`\n"""
            """Find issues created in a specific range: `"Created": "2017-01-01".."2017-01-30"`\n"""
            """Find issues created by currently logged in user: `"Author": me()"`\n"""
            """Find issues assigned to currently logged in user: `"Assignee": me()"`\n"""
            """Find issues created no earlier than 1 week and 1 day before today: `Created: > today() - "1w 1d"`\n"""
            """Complete instructions page is available here: https://yandex.ru/support/tracker/ru/user/query-filter\n"""
        )
    ),
]

instructions = """Tools for interacting with Yandex Tracker issue tracking system.
Use these tools to:
- Search and browse queues and issues, with Yandex Query Language (YQL)
- Search and manage projects, portfolios, and goals (project-management entities, distinct from queues)
- View issue details, comments, attachments, worklogs and change history
- Get information about users, statuses and issue types
- Look up agile boards, their columns and their sprints
- Read and manage queue components, which group a queue's issues by product, process or owner
- Create and edit issues, comments, worklogs and links (unless the server runs read-only)

In russian Yandex Tracker is called "Яндекс Трекер", "Трекер"; queues - "Очереди"; issues - "Задачи", "Таски", "ишью"; projects - "Проекты"; portfolios - "Портфели"; goals - "Цели"; boards - "доски"; sprints - "спринты"; components - "компоненты".

Boards have no queue field - a board collects whatever its own filter matches. To find the boards of a queue, try both ways: `boards_get_all` with `queue` matches the board's own filter, while reading a few issues of the queue with `issues_find` and looking at their `boards` field catches the boards that filter by something else (personal boards, for one).

Writing:
- `issue_update` takes an optional `version` for optimistic locking. Every change bumps it, including the queue triggers that fire right after creation, so the version returned by `issue_create` is routinely stale - re-read it with `issue_get`, or omit `version` to update the latest version unconditionally.
- Templates are read-only helpers: no write tool takes a template id. Read the template with `issue_template_get` / `comment_template_get` and pass its values as the write tool's own arguments.
- To mention or call users, use the `summonees` argument of the comment tools - a plain `@login` in the text notifies nobody.

Tools that accept a `fields` argument return only the fields you select. Use it to keep a large listing out of the context window while searching, then re-read the one record you need in full.

The server may be configured read-only, or to allow only some queues: a write tool that is missing, a rejected write, or a queue reported as "not found or not allowed" can be that configuration rather than missing data. Say so instead of retrying.

## Queues vs. projects/portfolios/goals

A "queue" (e.g. `SOMEPROJECT` in an issue key like `SOMEPROJECT-1`) is where issues live and get numbered - use `queues_get_all`, `issues_find`, etc. A "project"/"portfolio"/"goal" (`project_*`, `portfolio_*`, `goal_*` tools) is a separate project-management entity grouping progress across issues from possibly many queues. Entity ids come from `*_find` / `*_get` results, never from issue keys. Entity tools are also not covered by the server's queue restrictions, since an entity has no single queue.

## Linking issues, projects, portfolios, and goals together

- Issue -> project: set the issue's `project` field (on `issue_create`/`issue_update`) to `{"primary": <project shortId>, "secondary": [<other shortIds>]}`; the `shortId` comes from `project_get`/`project_find`. There is no issue-to-portfolio or issue-to-goal link; portfolios and goals track progress through the projects (and, for goals, other goals) linked into them.
- Containment - project/portfolio into a portfolio, goal into a parent goal: set `parent_entity` on the entity's create/update tool to `{"primary": <id>, "secondary": [<other ids>]}`.
- Other relationships (a project "depends on" another project, or "works towards" a goal): use the `links` param on `*_create`/`*_update`, e.g. `[{"relationship": "works towards", "entity": <goal id>}]`. `links` ADDS links and never replaces them: pass only new ones, since linking an already-linked pair fails. Links are write-only in the Tracker API - no tool can read or delete them (removing one is a manual step in the Tracker UI) - and on `*_update` they are applied only when the call also changes a field or carries a `comment`, so a links-only update is rejected.

## Fields and pagination

Every `project_*`/`portfolio_*`/`goal_*` read tool takes a `fields` selector; omitting it returns that tool's default subset, which is deliberately small. Custom (organization-defined) attributes cannot be requested through these tools.

With `page`/`per_page` tools, keep increasing `page` until the result set is exhausted. Tools answering with `{values, hits, pages}` tell you when to stop: the current page is the last one when `page` equals `pages`, and a null `pages` means no total is available, so keep paging until a page comes back empty. If you hit the context size limit, lower `per_page` and restart from `page=1`.

`boards_get_all`, `issue_get_changelog` and every `*_get_comments` tool use cursor pagination instead: pass the previous `next_cursor` as `cursor` until it is null. Do not change `per_page` mid-pagination; if you must, restart with `cursor` empty.
"""
