import httpx2
import pytest
from mcp import Client
from mcp.shared.auth import OAuthToken
from pydantic import AnyHttpUrl

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.oauth.stores.memory import InMemoryOAuthStore
from mcp_tracker.mcp.server import create_mcp_server
from tests.mcp.conftest import create_test_settings, make_test_lifespan
from tests.test_release_metadata import VERSION


@pytest.mark.parametrize(
    ("strict", "resource", "expected_status"),
    [
        (False, None, 200),
        (True, None, 401),
        (True, "http://127.0.0.1:8000/another-mcp", 401),
        (True, "http://127.0.0.1:8000/mcp", 200),
    ],
)
async def test_http_oauth_resource_binding(
    mock_app_context: AppContext,
    monkeypatch: pytest.MonkeyPatch,
    strict: bool,
    resource: str | None,
    expected_status: int,
) -> None:
    store = InMemoryOAuthStore()
    await store.save_oauth_token(
        OAuthToken.model_construct(access_token="test-token", expires_in=600),
        "test-client",
        [],
        resource,
    )
    monkeypatch.setattr("mcp_tracker.mcp.server.InMemoryOAuthStore", lambda: store)
    settings = create_test_settings().model_copy(
        update={
            "transport": "streamable-http",
            "oauth_enabled": True,
            "oauth_client_id": "test-client",
            "oauth_client_secret": "fixture",
            "oauth_use_scopes": False,
            "oauth_validate_token_resource": strict,
            "mcp_server_public_url": AnyHttpUrl("http://127.0.0.1:8000"),
        }
    )
    mcp = create_mcp_server(settings, lifespan=make_test_lifespan(mock_app_context))
    app = mcp.streamable_http_app(stateless_http=True, json_response=True)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            base_url="http://127.0.0.1:8000",
            transport=httpx2.ASGITransport(app=app),
        ) as http,
    ):
        response = await http.post(
            "/mcp",
            headers={
                "Accept": "application/json, text/event-stream",
                "Authorization": "Bearer test-token",
            },
            json={
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "clientInfo": {"name": "test", "version": "0"},
                    "capabilities": {},
                },
            },
        )
        assert response.status_code == expected_status
        if strict:
            metadata = await http.get("/.well-known/oauth-protected-resource/mcp")
            assert metadata.status_code == 200
            assert metadata.json()["resource"] == "http://127.0.0.1:8000/mcp"


# Read-only tool names (35 tools) - always registered
READ_ONLY_TOOL_NAMES = [
    # Queue tools (6)
    "queues_get_all",
    "queue_get_tags",
    "queue_get_versions",
    "queue_get_components",
    "queue_get_fields",
    "queue_get_metadata",
    # Component tools (1)
    "component_get",
    # Field tools (10)
    "get_global_fields",
    "get_statuses",
    "get_issue_types",
    "get_priorities",
    "get_resolutions",
    "issue_templates_get_all",
    "issue_template_get",
    "comment_templates_get_all",
    "comment_template_get",
    "issue_get_url",
    # Board tools (4)
    "boards_get_all",
    "board_get",
    "board_get_columns",
    "board_get_sprints",
    # Issue read tools (10)
    "issue_get",
    "issue_get_comments",
    "issue_get_links",
    "issues_find",
    "issues_count",
    "issue_get_worklogs",
    "issue_get_attachments",
    "issue_get_attachment_content",
    "issue_get_checklist",
    "issue_get_transitions",
    "issue_get_changelog",
    # User tools (4)
    "users_get_all",
    "users_search",
    "user_get",
    "user_get_current",
]

# Entity read tools - registered only when TRACKER_ENTITIES_ENABLED is set
ENTITY_READ_ONLY_TOOL_NAMES = [
    # Project entity tools (3)
    "project_get",
    "project_find",
    "project_get_comments",
    # Portfolio entity tools (3)
    "portfolio_get",
    "portfolio_find",
    "portfolio_get_comments",
    # Goal entity tools (3)
    "goal_get",
    "goal_find",
    "goal_get_comments",
]

# Write tool names - only registered when not in read-only mode
WRITE_TOOL_NAMES = [
    "queue_create_version",
    "component_create",
    "component_update",
    "component_delete",
    "issue_execute_transition",
    "issue_close",
    "issue_create",
    "issue_update",
    "issue_add_worklog",
    "issue_update_worklog",
    "issue_delete_worklog",
    "issue_add_comment",
    "issue_update_comment",
    "issue_delete_comment",
    "issue_delete_attachment",
    "issue_add_link",
    "issue_delete_link",
    "issue_move",
    "issue_add_checklist_items",
    "issue_update_checklist_item",
    "issue_delete_checklist_item",
]

# Entity write tools - require both write mode and TRACKER_ENTITIES_ENABLED
ENTITY_WRITE_TOOL_NAMES = [
    "entity_delete_attachment",
    "project_create",
    "project_update",
    "project_delete",
    "project_add_comment",
    "project_update_comment",
    "project_delete_comment",
    "project_add_checklist_item",
    "project_update_checklist_item",
    "project_move_checklist_item",
    "project_delete_checklist_item",
    "project_update_checklist",
    "project_delete_checklist",
    "portfolio_create",
    "portfolio_update",
    "portfolio_delete",
    "portfolio_add_comment",
    "portfolio_update_comment",
    "portfolio_delete_comment",
    "portfolio_add_checklist_item",
    "portfolio_update_checklist_item",
    "portfolio_move_checklist_item",
    "portfolio_delete_checklist_item",
    "portfolio_update_checklist",
    "portfolio_delete_checklist",
    "goal_create",
    "goal_update",
    "goal_delete",
    "goal_add_comment",
    "goal_update_comment",
    "goal_delete_comment",
]

# Tools that read local files - require both write mode and TRACKER_ATTACHMENT_UPLOAD_ENABLED
BASE_FILE_UPLOAD_TOOL_NAMES = [
    "issue_add_attachment_local",
    "attachment_add_temporary_local",
]

ISSUE_FILE_DOWNLOAD_TOOL_NAMES = ["issue_download_attachment_local"]

ENTITY_FILE_UPLOAD_TOOL_NAMES = ["entity_add_attachment_local"]
ENTITY_ATTACHMENT_RETRIEVAL_TOOL_NAMES = ["entity_get_attachments"]
FILE_UPLOAD_TOOL_NAMES = BASE_FILE_UPLOAD_TOOL_NAMES + ENTITY_FILE_UPLOAD_TOOL_NAMES
FILE_DOWNLOAD_TOOL_NAMES = ISSUE_FILE_DOWNLOAD_TOOL_NAMES

ALL_READ_ONLY_TOOL_NAMES = READ_ONLY_TOOL_NAMES + ENTITY_READ_ONLY_TOOL_NAMES
READ_ONLY_MODE_TOOL_NAMES = (
    ALL_READ_ONLY_TOOL_NAMES + ENTITY_ATTACHMENT_RETRIEVAL_TOOL_NAMES
)
ALL_WRITE_TOOL_NAMES = (
    WRITE_TOOL_NAMES
    + ENTITY_WRITE_TOOL_NAMES
    + FILE_UPLOAD_TOOL_NAMES
    + FILE_DOWNLOAD_TOOL_NAMES
)

# All tool names that should be registered in normal mode (entity tools enabled)
EXPECTED_TOOL_NAMES = READ_ONLY_MODE_TOOL_NAMES + ALL_WRITE_TOOL_NAMES


class TestToolRegistration:
    @pytest.mark.parametrize("tool_name", EXPECTED_TOOL_NAMES)
    async def test_tool_is_registered(
        self,
        client_session: Client,
        tool_name: str,
    ) -> None:
        result = await client_session.list_tools()

        tool_names = [tool.name for tool in result.tools]
        assert tool_name in tool_names, f"Tool '{tool_name}' is not registered"


class TestReadOnlyModeToolRegistration:
    """Test tool registration in read-only mode."""

    @pytest.mark.parametrize("tool_name", READ_ONLY_MODE_TOOL_NAMES)
    async def test_read_only_tools_are_registered(
        self,
        client_session_read_only: Client,
        tool_name: str,
    ) -> None:
        """Read-only tools should be registered in read-only mode."""
        result = await client_session_read_only.list_tools()

        tool_names = [tool.name for tool in result.tools]
        assert tool_name in tool_names, (
            f"Read-only tool '{tool_name}' should be registered in read-only mode"
        )

    @pytest.mark.parametrize("tool_name", ALL_WRITE_TOOL_NAMES)
    async def test_write_tools_are_not_registered(
        self,
        client_session_read_only: Client,
        tool_name: str,
    ) -> None:
        """Write tools should NOT be registered in read-only mode."""
        result = await client_session_read_only.list_tools()

        tool_names = [tool.name for tool in result.tools]
        assert tool_name not in tool_names, (
            f"Write tool '{tool_name}' should NOT be registered in read-only mode"
        )

    async def test_correct_tool_count_in_read_only_mode(
        self,
        client_session_read_only: Client,
    ) -> None:
        """Read-only mode should have only read-only tools."""
        result = await client_session_read_only.list_tools()

        assert len(result.tools) == len(READ_ONLY_MODE_TOOL_NAMES), (
            f"Expected {len(READ_ONLY_MODE_TOOL_NAMES)} tools in read-only mode, "
            f"got {len(result.tools)}"
        )

    async def test_correct_tool_count_in_normal_mode(
        self,
        client_session: Client,
    ) -> None:
        """Normal mode should have all tools (read-only + write)."""
        result = await client_session.list_tools()

        assert len(result.tools) == len(EXPECTED_TOOL_NAMES), (
            f"Expected {len(EXPECTED_TOOL_NAMES)} tools in normal mode, "
            f"got {len(result.tools)}"
        )


class TestEntityToolRegistration:
    """Entity tools are opt-in via TRACKER_ENTITIES_ENABLED (default off)."""

    @pytest.mark.parametrize(
        "tool_name",
        ENTITY_READ_ONLY_TOOL_NAMES
        + ENTITY_WRITE_TOOL_NAMES
        + ENTITY_FILE_UPLOAD_TOOL_NAMES
        + ENTITY_ATTACHMENT_RETRIEVAL_TOOL_NAMES,
    )
    async def test_entity_tools_are_not_registered_by_default(
        self,
        client_session_entities_disabled: Client,
        tool_name: str,
    ) -> None:
        result = await client_session_entities_disabled.list_tools()

        tool_names = [tool.name for tool in result.tools]
        assert tool_name not in tool_names, (
            f"Entity tool '{tool_name}' should NOT be registered when "
            f"tracker_entities_enabled is False"
        )

    @pytest.mark.parametrize(
        "tool_name",
        READ_ONLY_TOOL_NAMES
        + WRITE_TOOL_NAMES
        + BASE_FILE_UPLOAD_TOOL_NAMES
        + ISSUE_FILE_DOWNLOAD_TOOL_NAMES,
    )
    async def test_non_entity_tools_stay_registered(
        self,
        client_session_entities_disabled: Client,
        tool_name: str,
    ) -> None:
        result = await client_session_entities_disabled.list_tools()

        tool_names = [tool.name for tool in result.tools]
        assert tool_name in tool_names

    async def test_correct_tool_count_with_entities_disabled(
        self,
        client_session_entities_disabled: Client,
    ) -> None:
        result = await client_session_entities_disabled.list_tools()

        expected = (
            len(READ_ONLY_TOOL_NAMES)
            + len(WRITE_TOOL_NAMES)
            + len(BASE_FILE_UPLOAD_TOOL_NAMES)
            + len(ISSUE_FILE_DOWNLOAD_TOOL_NAMES)
        )
        assert len(result.tools) == expected, (
            f"Expected {expected} tools with entity tools disabled, "
            f"got {len(result.tools)}"
        )


class TestFileUploadToolRegistration:
    """`issue_add_attachment_local` reads local files, so it needs its own opt-in
    (TRACKER_ATTACHMENT_UPLOAD_ENABLED, default off) on top of a writable server."""

    @pytest.mark.parametrize(
        ("read_only", "attachment_upload_enabled", "registered"),
        [
            pytest.param(False, False, False, id="default-flag-off"),
            pytest.param(True, True, False, id="read-only-despite-flag"),
            pytest.param(True, False, False, id="read-only-flag-off"),
            pytest.param(False, True, True, id="enabled"),
        ],
    )
    @pytest.mark.parametrize("tool_name", FILE_UPLOAD_TOOL_NAMES)
    async def test_registered_only_when_enabled_and_writable(
        self,
        tool_name: str,
        read_only: bool,
        attachment_upload_enabled: bool,
        registered: bool,
    ) -> None:
        server = create_mcp_server(
            settings=create_test_settings(
                read_only=read_only, attachment_upload_enabled=attachment_upload_enabled
            )
        )

        tool_names = {tool.name for tool in await server.list_tools()}

        assert (tool_name in tool_names) is registered

    async def test_the_flag_gates_nothing_else(self) -> None:
        enabled = create_mcp_server(settings=create_test_settings())
        disabled = create_mcp_server(
            settings=create_test_settings(attachment_upload_enabled=False)
        )

        enabled_names = {tool.name for tool in await enabled.list_tools()}
        disabled_names = {tool.name for tool in await disabled.list_tools()}

        assert enabled_names - disabled_names == set(FILE_UPLOAD_TOOL_NAMES)


@pytest.mark.parametrize(
    "tool_name", ["issue_delete_attachment", "entity_delete_attachment"]
)
async def test_attachment_deletion_is_available_over_http_without_local_files(
    tool_name: str,
) -> None:
    settings = create_test_settings(
        attachment_upload_enabled=False, attachment_download_enabled=False
    )
    settings.transport = "streamable-http"
    settings.tracker_attachments_dir = None
    tools = {tool.name: tool for tool in await create_mcp_server(settings).list_tools()}
    annotations = tools[tool_name].annotations
    assert annotations is not None and annotations.destructive_hint
    assert annotations.read_only_hint is False


async def test_local_download_has_its_own_opt_in() -> None:
    enabled = create_mcp_server(
        settings=create_test_settings(attachment_upload_enabled=False)
    )
    disabled = create_mcp_server(
        settings=create_test_settings(
            attachment_upload_enabled=False, attachment_download_enabled=False
        )
    )

    enabled_names = {tool.name for tool in await enabled.list_tools()}
    disabled_names = {tool.name for tool in await disabled.list_tools()}
    assert enabled_names - disabled_names == set(FILE_DOWNLOAD_TOOL_NAMES)
    assert not enabled_names.intersection(FILE_UPLOAD_TOOL_NAMES)


class TestResourceRegistration:
    async def test_configuration_resource_is_registered(
        self,
        client_session: Client,
    ) -> None:
        """The configuration resource is a template (optional query variables),
        so it is listed under `resources/templates/list`, not `resources/list`."""
        result = await client_session.list_resource_templates()

        templates = [t.uri_template for t in result.resource_templates]
        assert "tracker-mcp://configuration{?cloudOrgId,orgId}" in templates


class TestServerConfiguration:
    async def test_server_has_correct_name(
        self,
        client_session: Client,
    ) -> None:
        # `Client.__aenter__` already negotiated the connection; on a modern
        # (2026-07-28) connection the identity arrives as a `_meta` stamp,
        # which is optional - so `server_info` is `None` for an anonymous
        # server, and the first assert is what tells that apart from a rename.
        assert client_session.server_info is not None
        assert client_session.server_info.name == "Yandex Tracker MCP Server"

    async def test_server_reports_the_package_version(
        self,
        client_session: Client,
    ) -> None:
        """`serverInfo.version` is read from the installed package metadata and
        is deliberately empty when that is missing - so a distribution name
        drifting from `pyproject.toml` would report "" with every test green."""
        assert client_session.server_info is not None
        assert client_session.server_info.version == VERSION

    async def test_server_has_instructions(
        self,
        client_session: Client,
    ) -> None:
        instructions = client_session.instructions

        assert instructions is not None
        assert len(instructions) > 0
