import json
from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer
from mcp.shared.exceptions import MCPError
from mcp.types import TextResourceContents

from mcp_tracker.mcp.context import AppContext

CONFIGURATION_URI = "tracker-mcp://configuration"


def _configuration_text(contents: Sequence[object]) -> str:
    assert len(contents) > 0
    content = contents[0]
    assert isinstance(content, TextResourceContents)
    assert content.text is not None
    return content.text


class TestConfigurationResource:
    async def test_read_returns_configuration(
        self,
        client_session: Client,
        upload_root: Path,
    ) -> None:
        result = await client_session.read_resource(CONFIGURATION_URI)

        # The content should be text containing configuration data
        content = _configuration_text(result.contents)
        assert str(upload_root) not in content
        assert "attachments_dir" not in content

    async def test_contains_expected_fields(
        self,
        client_session: Client,
    ) -> None:
        result = await client_session.read_resource(CONFIGURATION_URI)

        content_text = _configuration_text(result.contents)
        # Verify the configuration contains expected field names
        assert "read_only" in content_text
        assert "cache_enabled" in content_text
        assert "attachment_upload_enabled" in content_text
        assert "attachment_download_enabled" in content_text

    async def test_plain_uri_reports_the_configured_organization(
        self,
        client_session: Client,
    ) -> None:
        """Without a query variable the template still matches and the
        settings' organization is what comes back."""
        result = await client_session.read_resource(CONFIGURATION_URI)

        configuration = json.loads(_configuration_text(result.contents))
        assert configuration["cloud_org_id"] is None
        assert configuration["org_id"] == "test-org"

    @pytest.mark.parametrize(
        ("query", "expected_org", "expected_cloud"),
        [
            ("", None, "from-http"),
            ("?orgId=from-uri", "from-uri", None),
            ("?cloudOrgId=from-uri", None, "from-uri"),
        ],
        ids=["http-over-server", "uri-over-http", "uri-cloud"],
    )
    async def test_organization_precedence(
        self,
        mcp_server: MCPServer[AppContext],
        query: str,
        expected_org: str | None,
        expected_cloud: str | None,
    ) -> None:
        app = mcp_server.streamable_http_app(stateless_http=True, json_response=True)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http,
            Client(
                streamable_http_client(
                    "http://localhost:8000/mcp?cloudOrgId=from-http", http_client=http
                )
            ) as client,
        ):
            result = await client.read_resource(f"{CONFIGURATION_URI}{query}")

        configuration = json.loads(_configuration_text(result.contents))
        assert configuration["org_id"] == expected_org
        assert configuration["cloud_org_id"] == expected_cloud

    async def test_rejects_two_explicit_organizations(
        self, client_session: Client
    ) -> None:
        with pytest.raises(MCPError, match="Only one of org_id or cloud_org_id"):
            await client_session.read_resource(
                f"{CONFIGURATION_URI}?orgId=one&cloudOrgId=two"
            )
