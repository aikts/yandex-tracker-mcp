from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from mcp.client.session import ClientSession, ElicitationFnT
from mcp.server import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult
from starlette.testclient import TestClient

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.server import Lifespan, create_mcp_server
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.proto.attachments import AttachmentsProtocol
from mcp_tracker.tracker.proto.boards import BoardsProtocol
from mcp_tracker.tracker.proto.components import ComponentsProtocol
from mcp_tracker.tracker.proto.entities import EntitiesProtocol
from mcp_tracker.tracker.proto.fields import GlobalDataProtocol
from mcp_tracker.tracker.proto.issues import IssueProtocol
from mcp_tracker.tracker.proto.queues import QueuesProtocol
from mcp_tracker.tracker.proto.templates import TemplatesProtocol
from mcp_tracker.tracker.proto.types.pagination import PaginatedResult
from mcp_tracker.tracker.proto.users import UsersProtocol


@asynccontextmanager
async def safe_client_session(
    mcp_server: FastMCP[Any],
    elicitation_callback: ElicitationFnT | None = None,
) -> AsyncIterator[ClientSession]:
    """Context manager wrapper that handles anyio teardown issues.

    The MCP SDK's create_connected_server_and_client_session uses anyio
    task groups that can fail during cleanup in pytest-asyncio environments.
    This wrapper suppresses those cleanup errors since the test has already
    completed successfully at that point.
    """
    ctx_mgr = create_connected_server_and_client_session(
        mcp_server, raise_exceptions=True, elicitation_callback=elicitation_callback
    )
    session = await ctx_mgr.__aenter__()
    try:
        yield session
    finally:
        with suppress(RuntimeError, ExceptionGroup):
            await ctx_mgr.__aexit__(None, None, None)


def page(
    values: list[Any], *, hits: int | None = None, pages: int | None = None
) -> PaginatedResult[Any]:
    """Wrap a list of items the way a paginated protocol method returns them."""
    return PaginatedResult[Any](values=values, hits=hits, pages=pages)


def get_tool_result_content(result: CallToolResult) -> Any:
    """Extract content from a tool result using structuredContent.

    FastMCP populates structuredContent with the tool's return value:
    - Single Pydantic model: structuredContent is the model dict directly
    - Primitives (str, int) and lists: structuredContent = {'result': value}

    Args:
        result: The CallToolResult from client_session.call_tool()

    Returns:
        The tool's return value (dict, list, str, int, etc.)
    """
    structured = result.structuredContent
    assert structured is not None, "Tool result has no structuredContent"

    # If structuredContent has a 'result' key, return that (primitives, lists)
    # Otherwise return the whole dict (single Pydantic model)
    if isinstance(structured, dict) and "result" in structured:
        return structured["result"]
    return structured


def create_test_settings(
    limit_queues: list[str] | None = None,
    read_only: bool = False,
    read_only_queues: list[str] | None = None,
    entities_enabled: bool = True,
    attachment_upload_enabled: bool = True,
    attachment_download_enabled: bool = True,
    attachments_dir: Path | None = None,
    user_header: str | None = None,
    comment_signature_enabled: bool = False,
) -> Settings:
    """Create Settings for testing with minimal required configuration.

    The opt-in groups (entity tools, file upload) default to on, so the default
    server exposes the whole tool surface the docs have to cover.

    `model_construct` skips validation, so the queue lists go through
    `decode_queue_keys` explicitly - tests must see the same normalised sets a
    real load produces, not the raw lists they were written with.
    """
    return Settings.model_construct(
        tracker_token="test-token",
        tracker_org_id="test-org",
        tracker_cloud_org_id=None,
        tracker_limit_queues=Settings.decode_queue_keys(limit_queues),
        tracker_read_only=read_only,
        tracker_read_only_queues=Settings.decode_queue_keys(read_only_queues),
        tracker_entities_enabled=entities_enabled,
        tracker_user_header=user_header,
        tracker_comment_signature_enabled=comment_signature_enabled,
        tracker_attachment_upload_enabled=attachment_upload_enabled,
        tracker_attachment_download_enabled=attachment_download_enabled,
        tracker_attachments_dir=attachments_dir or Path.cwd().resolve(),
        tools_cache_enabled=False,
        oauth_enabled=False,
        host="0.0.0.0",
        port=8000,
        transport="stdio",
        tracker_api_base_url="https://api.tracker.yandex.net",
        tracker_iam_token=None,
        tracker_sa_key_id=None,
        tracker_sa_service_account_id=None,
        tracker_sa_private_key=None,
    )


@pytest.fixture
def upload_root(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "upload-root"
    root.mkdir()
    return root


@pytest.fixture
def test_settings(upload_root: Path) -> Settings:
    """Create Settings for testing with minimal required configuration."""
    return create_test_settings(attachments_dir=upload_root)


@pytest.fixture
def test_settings_with_queue_limits(upload_root: Path) -> Settings:
    """Settings with queue restrictions enabled."""
    return create_test_settings(
        limit_queues=["ALLOWED", "PERMITTED"], attachments_dir=upload_root
    )


@pytest.fixture
def mock_queues_protocol() -> AsyncMock:
    """Create a mock QueuesProtocol."""
    return AsyncMock(spec=QueuesProtocol)


@pytest.fixture
def mock_attachments_protocol() -> AsyncMock:
    return AsyncMock(spec=AttachmentsProtocol)


@pytest.fixture
def mock_issues_protocol() -> AsyncMock:
    """Create a mock IssueProtocol."""
    return AsyncMock(spec=IssueProtocol)


@pytest.fixture
def mock_fields_protocol() -> AsyncMock:
    """Create a mock GlobalDataProtocol."""
    return AsyncMock(spec=GlobalDataProtocol)


@pytest.fixture
def mock_templates_protocol() -> AsyncMock:
    """Create a mock TemplatesProtocol."""
    return AsyncMock(spec=TemplatesProtocol)


@pytest.fixture
def mock_users_protocol() -> AsyncMock:
    """Create a mock UsersProtocol."""
    return AsyncMock(spec=UsersProtocol)


@pytest.fixture
def mock_entities_protocol() -> AsyncMock:
    """Create a mock EntitiesProtocol."""
    return AsyncMock(spec=EntitiesProtocol)


@pytest.fixture
def mock_boards_protocol() -> AsyncMock:
    """Create a mock BoardsProtocol."""
    return AsyncMock(spec=BoardsProtocol)


@pytest.fixture
def mock_components_protocol() -> AsyncMock:
    """Create a mock ComponentsProtocol."""
    return AsyncMock(spec=ComponentsProtocol)


@pytest.fixture
def mock_app_context(
    mock_attachments_protocol: AsyncMock,
    mock_queues_protocol: AsyncMock,
    mock_issues_protocol: AsyncMock,
    mock_fields_protocol: AsyncMock,
    mock_templates_protocol: AsyncMock,
    mock_users_protocol: AsyncMock,
    mock_entities_protocol: AsyncMock,
    mock_boards_protocol: AsyncMock,
    mock_components_protocol: AsyncMock,
) -> AppContext:
    """Create AppContext with mock protocols."""
    return AppContext(
        attachments=mock_attachments_protocol,
        queues=mock_queues_protocol,
        issues=mock_issues_protocol,
        fields=mock_fields_protocol,
        templates=mock_templates_protocol,
        users=mock_users_protocol,
        entities=mock_entities_protocol,
        boards=mock_boards_protocol,
        components=mock_components_protocol,
    )


def make_test_lifespan(app_context: AppContext) -> Lifespan:
    """Create a test lifespan that yields the given AppContext."""

    @asynccontextmanager
    async def test_lifespan(_server: FastMCP[Any]) -> AsyncIterator[AppContext]:
        yield app_context

    return test_lifespan


def call_tool_over_http(
    app_context: AppContext,
    settings: Settings,
    name: str,
    arguments: dict[str, Any],
    headers: dict[str, str],
) -> CallToolResult:
    """Call a tool over HTTP, the only transport that carries request headers."""
    server = create_mcp_server(
        settings=settings, lifespan=make_test_lifespan(app_context)
    )
    with TestClient(server.streamable_http_app()) as http:
        response = http.post(
            "/mcp",
            headers={"Accept": "application/json", **headers},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
    return CallToolResult.model_validate(response.json()["result"])


@pytest.fixture
def mcp_server(test_settings: Settings, mock_app_context: AppContext) -> FastMCP[Any]:
    """Create test MCP server using the refactored create_mcp_server."""
    return create_mcp_server(
        settings=test_settings,
        lifespan=make_test_lifespan(mock_app_context),
    )


@pytest.fixture
def mcp_server_with_queue_limits(
    test_settings_with_queue_limits: Settings,
    mock_app_context: AppContext,
) -> FastMCP[Any]:
    """Create test MCP server with queue restrictions."""
    return create_mcp_server(
        settings=test_settings_with_queue_limits,
        lifespan=make_test_lifespan(mock_app_context),
    )


@pytest_asyncio.fixture(loop_scope="function")
async def client_session(
    mcp_server: FastMCP[Any],
) -> AsyncIterator[ClientSession]:
    """Create connected client session for testing MCP tools."""
    async with safe_client_session(mcp_server) as session:
        yield session


@pytest_asyncio.fixture(loop_scope="function")
async def client_session_with_limits(
    mcp_server_with_queue_limits: FastMCP[Any],
) -> AsyncIterator[ClientSession]:
    """Create connected client session with queue restrictions."""
    async with safe_client_session(mcp_server_with_queue_limits) as session:
        yield session


@pytest.fixture
def test_settings_entities_disabled() -> Settings:
    """Settings with the default (opt-out) entity tool configuration."""
    return create_test_settings(entities_enabled=False)


@pytest.fixture
def mcp_server_entities_disabled(
    test_settings_entities_disabled: Settings,
    mock_app_context: AppContext,
) -> FastMCP[Any]:
    """Create test MCP server without project/portfolio/goal tools."""
    return create_mcp_server(
        settings=test_settings_entities_disabled,
        lifespan=make_test_lifespan(mock_app_context),
    )


@pytest_asyncio.fixture(loop_scope="function")
async def client_session_entities_disabled(
    mcp_server_entities_disabled: FastMCP[Any],
) -> AsyncIterator[ClientSession]:
    """Create connected client session with entity tools disabled."""
    async with safe_client_session(mcp_server_entities_disabled) as session:
        yield session


@pytest.fixture
def test_settings_with_read_only_queues(upload_root: Path) -> Settings:
    """Settings with per-queue read-only access configured.

    Write tools are registered globally, but mutations targeting a queue in
    ``tracker_read_only_queues`` are rejected. ``READONLY`` is read-only while
    other queues (e.g. ``TEST``) remain read-write.
    """
    return create_test_settings(
        read_only_queues=["READONLY"], attachments_dir=upload_root
    )


@pytest.fixture
def mcp_server_with_read_only_queues(
    test_settings_with_read_only_queues: Settings,
    mock_app_context: AppContext,
) -> FastMCP[Any]:
    """Create test MCP server with per-queue read-only access."""
    return create_mcp_server(
        settings=test_settings_with_read_only_queues,
        lifespan=make_test_lifespan(mock_app_context),
    )


@pytest_asyncio.fixture(loop_scope="function")
async def client_session_with_read_only_queues(
    mcp_server_with_read_only_queues: FastMCP[Any],
) -> AsyncIterator[ClientSession]:
    """Create connected client session with per-queue read-only access."""
    async with safe_client_session(mcp_server_with_read_only_queues) as session:
        yield session


@pytest.fixture
def test_settings_read_only() -> Settings:
    """Settings with read-only mode enabled."""
    return create_test_settings(read_only=True)


@pytest.fixture
def mcp_server_read_only(
    test_settings_read_only: Settings,
    mock_app_context: AppContext,
) -> FastMCP[Any]:
    """Create test MCP server in read-only mode."""
    return create_mcp_server(
        settings=test_settings_read_only,
        lifespan=make_test_lifespan(mock_app_context),
    )


@pytest_asyncio.fixture(loop_scope="function")
async def client_session_read_only(
    mcp_server_read_only: FastMCP[Any],
) -> AsyncIterator[ClientSession]:
    """Create connected client session for read-only server."""
    async with safe_client_session(mcp_server_read_only) as session:
        yield session
