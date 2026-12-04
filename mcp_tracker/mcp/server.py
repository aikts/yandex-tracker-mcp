import base64
import importlib.metadata
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

import yarl
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult
from pydantic import AnyHttpUrl

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.oauth.provider import YandexOAuthAuthorizationServerProvider
from mcp_tracker.mcp.oauth.store import OAuthStore
from mcp_tracker.mcp.oauth.stores.memory import InMemoryOAuthStore
from mcp_tracker.mcp.oauth.stores.redis import RedisOAuthStore
from mcp_tracker.mcp.params import instructions
from mcp_tracker.mcp.resources import register_resources
from mcp_tracker.mcp.tools import register_all_tools
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.caching.client import make_cached_protocols
from mcp_tracker.tracker.custom.client import ServiceAccountSettings, TrackerClient
from mcp_tracker.tracker.custom.errors import YandexTrackerError
from mcp_tracker.tracker.proto.attachments import AttachmentsProtocol
from mcp_tracker.tracker.proto.boards import BoardsProtocol
from mcp_tracker.tracker.proto.components import ComponentsProtocol
from mcp_tracker.tracker.proto.entities import EntitiesProtocol
from mcp_tracker.tracker.proto.fields import GlobalDataProtocol
from mcp_tracker.tracker.proto.issues import IssueProtocol
from mcp_tracker.tracker.proto.queues import QueuesProtocol
from mcp_tracker.tracker.proto.templates import TemplatesProtocol
from mcp_tracker.tracker.proto.users import UsersProtocol

# Type alias for lifespan
Lifespan = Callable[[MCPServer[AppContext]], AbstractAsyncContextManager[AppContext]]


class TrackerMCPServer(MCPServer[AppContext]):
    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Context[AppContext] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        try:
            return await super().call_tool(name, arguments, context)
        except UnexpectedToolError as error:
            # The SDK keeps the original tool or resolver exception as the cause.
            cause = error.__cause__
            if isinstance(cause, YandexTrackerError):
                raise ToolError(f"{error}: {cause}") from cause
            raise


def _package_version() -> str:
    """Version reported to clients as `serverInfo.version`.

    Empty when the package metadata is unavailable (e.g. a source checkout
    that was never installed) - the SDK's own default.
    """
    try:
        return importlib.metadata.version("yandex-tracker-mcp")
    except importlib.metadata.PackageNotFoundError:
        return ""


def _parse_encryption_keys(keys_str: str | None) -> list[bytes] | None:
    """Parse comma-separated base64-encoded 32-byte encryption keys."""
    if not keys_str:
        return None

    keys: list[bytes] = []
    for i, key_b64 in enumerate(keys_str.split(","), start=1):
        if not (key_b64 := key_b64.strip()):
            continue
        try:
            key_bytes = base64.b64decode(key_b64)
        except Exception as e:
            raise ValueError(f"Encryption key {i} is not valid base64: {e}") from e
        if len(key_bytes) != 32:
            raise ValueError(
                f"Encryption key {i} must be 32 bytes, got {len(key_bytes)}"
            )
        keys.append(key_bytes)

    return keys if keys else None


def make_tracker_lifespan(settings: Settings) -> Lifespan:
    """Factory function to create tracker lifespan with given settings."""

    @asynccontextmanager
    async def tracker_lifespan(
        server: MCPServer[AppContext],
    ) -> AsyncIterator[AppContext]:
        service_account_settings: ServiceAccountSettings | None = None
        if (
            settings.tracker_sa_key_id
            and settings.tracker_sa_service_account_id
            and settings.tracker_sa_private_key
        ):
            service_account_settings = ServiceAccountSettings(
                key_id=settings.tracker_sa_key_id,
                service_account_id=settings.tracker_sa_service_account_id,
                private_key=settings.tracker_sa_private_key,
            )

        tracker = TrackerClient(
            base_url=settings.tracker_api_base_url,
            token=settings.tracker_token,
            token_type=settings.oauth_token_type,
            iam_token=settings.tracker_iam_token,
            service_account=service_account_settings,
            cloud_org_id=settings.tracker_cloud_org_id,
            org_id=settings.tracker_org_id,
            timeout=settings.tracker_api_timeout,
            upload_timeout=settings.tracker_attachment_upload_timeout,
        )

        attachments: AttachmentsProtocol = tracker
        queues: QueuesProtocol = tracker
        issues: IssueProtocol = tracker
        global_data: GlobalDataProtocol = tracker
        templates: TemplatesProtocol = tracker
        users: UsersProtocol = tracker
        entities: EntitiesProtocol = tracker
        boards: BoardsProtocol = tracker
        components: ComponentsProtocol = tracker
        if settings.tools_cache_enabled:
            cache_collection = make_cached_protocols(settings.cache_kwargs())
            attachments = cache_collection.attachments(attachments)
            queues = cache_collection.queues(queues)
            issues = cache_collection.issues(issues)
            global_data = cache_collection.global_data(global_data)
            templates = cache_collection.templates(templates)
            users = cache_collection.users(users)
            entities = cache_collection.entities(entities)
            boards = cache_collection.boards(boards)
            components = cache_collection.components(components)

        try:
            await tracker.prepare()

            yield AppContext(
                attachments=attachments,
                queues=queues,
                issues=issues,
                fields=global_data,
                templates=templates,
                users=users,
                entities=entities,
                boards=boards,
                components=components,
            )
        finally:
            await tracker.close()

    return tracker_lifespan


def create_mcp_server(
    settings: Settings,
    lifespan: Lifespan | None = None,
) -> MCPServer[AppContext]:
    """Create MCP server with given settings and optional custom lifespan.

    Args:
        settings: Application settings
        lifespan: Optional custom lifespan. If None, uses make_tracker_lifespan(settings)
    """
    if lifespan is None:
        lifespan = make_tracker_lifespan(settings)

    auth_server_provider: YandexOAuthAuthorizationServerProvider | None = None
    auth_settings: AuthSettings | None = None

    if settings.oauth_enabled:
        assert settings.oauth_client_id, "OAuth client ID must be set."
        assert settings.oauth_client_secret, "OAuth client secret must be set."
        assert settings.mcp_server_public_url, "MCP server public url must be set."

        oauth_store: OAuthStore

        if settings.oauth_store == "memory":
            oauth_store = InMemoryOAuthStore()
        elif settings.oauth_store == "redis":
            encryption_keys = _parse_encryption_keys(settings.oauth_encryption_keys)
            if not encryption_keys:
                raise ValueError(
                    "OAUTH_ENCRYPTION_KEYS must be set when using Redis OAuth store. "
                    "Generate a key with: "
                    'python3 -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"'
                )

            oauth_store = RedisOAuthStore(
                endpoint=settings.redis_endpoint,
                port=settings.redis_port,
                db=settings.redis_db,
                password=settings.redis_password,
                pool_max_size=settings.redis_pool_max_size,
                encryption_keys=encryption_keys,
            )
        else:
            raise ValueError(
                f"Unsupported OAuth store: {settings.oauth_store}. "
                "Supported values are 'memory' and 'redis'."
            )

        scopes: list[str] | None = None
        if settings.oauth_use_scopes:
            if settings.tracker_read_only:
                scopes = ["tracker:read"]
            else:
                scopes = ["tracker:read", "tracker:write"]

        server_url = yarl.URL(str(settings.mcp_server_public_url))
        resource_url = settings.mcp_server_public_url
        if settings.oauth_validate_token_resource:
            endpoint = "sse" if settings.transport == "sse" else "mcp"
            resource_url = AnyHttpUrl(str(server_url / endpoint))

        auth_server_provider = YandexOAuthAuthorizationServerProvider(
            client_id=settings.oauth_client_id,
            client_secret=settings.oauth_client_secret,
            server_url=server_url,
            yandex_oauth_issuer=yarl.URL(str(settings.oauth_server_url)),
            store=oauth_store,
            scopes=scopes,
            use_scopes=settings.oauth_use_scopes,
            required_resource=resource_url
            if settings.oauth_validate_token_resource
            else None,
        )

        auth_settings = AuthSettings(
            issuer_url=settings.mcp_server_public_url,
            required_scopes=scopes,
            resource_server_url=resource_url,
            validate_token_resource=settings.oauth_validate_token_resource,
            client_registration_options=ClientRegistrationOptions(
                enabled=True,
                valid_scopes=scopes,
                default_scopes=scopes,
            ),
        )

    if settings.tracker_attachment_upload_enabled and not settings.tracker_read_only:
        upload_instructions = (
            "To attach a named file to an existing issue, call `issue_add_attachment_local` first. "
            'For example, “залей 2.txt в эту задачу” means pass the current issue key and file_path="2.txt". '
            "The server opens the supplied relative path in its configured attachment directory. "
            "Skip workspace searches, shell commands, configuration inspection and attachment listings. "
            "If the file is missing, ask the user for its path relative to the attachment directory. "
            "For a new issue or a comment, stage the file with `attachment_add_temporary_local`."
        )
        if settings.tracker_entities_enabled:
            upload_instructions += " For an existing project, portfolio or goal, use `entity_add_attachment_local`."
    else:
        upload_instructions = (
            "Local file uploads are unavailable on this connection. If asked to upload a file, "
            "report this to the user and skip local filesystem searches."
        )

    # Transport options (host, port, stateless_http, json_response) are passed
    # to `run()` by `mcp_tracker.__main__`, not to the constructor.
    server = TrackerMCPServer(
        name="Yandex Tracker MCP Server",
        instructions=f"{instructions}\n## Local file uploads\n\n{upload_instructions}",
        version=_package_version(),
        lifespan=lifespan,
        auth_server_provider=auth_server_provider,
        auth=auth_settings,
    )

    if auth_server_provider is not None:
        server.custom_route(
            "/oauth/yandex/callback",
            methods=["GET"],
            name="oauth_yandex_callback",
        )(auth_server_provider.handle_yandex_callback)

    register_resources(settings, server)
    register_all_tools(settings, server)

    return server
