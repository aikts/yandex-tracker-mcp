from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from pydantic import BaseModel

from mcp_tracker.mcp.context import AppContext
from mcp_tracker.mcp.utils import get_yandex_auth
from mcp_tracker.settings import Settings
from mcp_tracker.tracker.custom.auth import resolve_organization
from mcp_tracker.tracker.custom.errors import TrackerAuthConfigError


class YandexTrackerMCPConfigurationResponse(BaseModel):
    cloud_org_id: str | None
    org_id: str | None
    read_only: bool
    cache_enabled: bool
    entities_enabled: bool
    attachment_upload_enabled: bool
    attachment_download_enabled: bool


def register_resources(settings: Settings, mcp: MCPServer[AppContext]) -> None:
    # A template rather than a static resource: a static `@mcp.resource()`
    # handler cannot receive `Context` in mcp 2.x, and the request is what
    # carries the per-call organization override (`?cloudOrgId=` / `?orgId=`
    # on the HTTP request, see `get_yandex_auth`). The query variables are
    # optional, so plain `tracker-mcp://configuration` still matches; the
    # resource is listed under `resources/templates/list`.
    @mcp.resource(
        "tracker-mcp://configuration{?cloudOrgId,orgId}",
        description="Retrieve configured Yandex Tracker MCP configuration.",
    )
    async def tracker_mcp_configuration(
        ctx: Context[AppContext],
        cloudOrgId: str | None = None,
        orgId: str | None = None,
    ) -> YandexTrackerMCPConfigurationResponse:
        auth = await get_yandex_auth(ctx)
        try:
            org_id, cloud_org_id = resolve_organization(
                (orgId, cloudOrgId),
                (auth.org_id, auth.cloud_org_id),
                (settings.tracker_org_id, settings.tracker_cloud_org_id),
            )
        except TrackerAuthConfigError as exc:
            raise ResourceError(str(exc)) from exc

        return YandexTrackerMCPConfigurationResponse(
            cloud_org_id=cloud_org_id,
            org_id=org_id,
            read_only=settings.tracker_read_only,
            cache_enabled=settings.tools_cache_enabled,
            entities_enabled=settings.tracker_entities_enabled,
            attachment_upload_enabled=settings.tracker_attachment_upload_enabled,
            attachment_download_enabled=settings.tracker_attachment_download_enabled,
        )
