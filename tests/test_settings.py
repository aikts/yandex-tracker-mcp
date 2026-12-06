"""Validate the opt-in settings for local attachment tools."""

import os
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from mcp_tracker.settings import Settings

ENV_PREFIXES = ("TRACKER_", "OAUTH_", "MCP_", "TRANSPORT", "TOOLS_CACHE_")

# Provide valid provider settings so transport validation is tested separately.
OAUTH_SETTINGS: dict[str, Any] = {
    "oauth_enabled": True,
    "oauth_client_id": "client-id",
    "oauth_client_secret": "client-secret",
    "mcp_server_public_url": "https://mcp.example.com",
}


LOCAL_ATTACHMENT_FLAGS = [
    "tracker_attachment_upload_enabled",
    "tracker_attachment_download_enabled",
]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep the developer's own environment and `.env` out of what these tests load."""
    monkeypatch.chdir(tmp_path)
    for name in [name for name in os.environ if name.startswith(ENV_PREFIXES)]:
        monkeypatch.delenv(name)


def load_settings(**overrides: Any) -> Settings:
    return Settings(
        tracker_token="test-token",
        tracker_org_id="test-org",
        **overrides,
    )


def test_request_state_key_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    key = "fixture-" * 4
    assert load_settings().mcp_request_state_key is None
    monkeypatch.setenv("MCP_REQUEST_STATE_KEY", key)
    settings = load_settings()
    assert settings.mcp_request_state_key is not None
    assert settings.mcp_request_state_key.get_secret_value() == key
    assert key not in repr(settings)
    assert "mcp_request_state_key" not in settings.model_dump()


def test_request_state_key_rejects_short_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_REQUEST_STATE_KEY", "short-secret")
    with pytest.raises(ValidationError) as exc:
        load_settings()
    assert exc.value.errors()[0]["loc"] == ("mcp_request_state_key",)
    assert "short-secret" not in str(exc.value)


@pytest.mark.parametrize(
    "name", ["TRACKER_ATTACHMENT_UPLOAD_TIMEOUT", "TRACKER_ATTACHMENT_DOWNLOAD_TIMEOUT"]
)
@pytest.mark.parametrize("value", ["0", "-1", "inf", "nan"])
def test_transfer_timeout_requires_finite_positive_budget(
    name: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as exc:
        load_settings()
    assert exc.value.errors()[0]["loc"] == (name.lower(),)


class TestFileUploadDefaults:
    def test_file_upload_is_off_by_default(self) -> None:
        settings = load_settings()
        assert settings.tracker_attachment_upload_enabled is False
        assert settings.tracker_attachment_download_enabled is False

    def test_upload_timeout_has_its_own_default(self) -> None:
        settings = load_settings()

        assert settings.tracker_attachment_upload_timeout == 300
        assert settings.tracker_attachment_upload_timeout > settings.tracker_api_timeout

    def test_attachment_upload_timeout_reads_its_env_variable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TRACKER_ATTACHMENT_UPLOAD_TIMEOUT", "42.5")
        assert load_settings().tracker_attachment_upload_timeout == 42.5


class TestFileUploadTransportGuard:
    def test_accepted_on_stdio(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("TRACKER_ATTACHMENT_UPLOAD_ENABLED", "true")

        monkeypatch.setenv("TRACKER_ATTACHMENTS_DIR", str(tmp_path))

        settings = load_settings()

        assert settings.transport == "stdio"
        assert settings.tracker_attachment_upload_enabled is True
        assert settings.tracker_attachments_dir == tmp_path.resolve()
        assert str(tmp_path) not in repr(settings)
        assert "tracker_attachments_dir" not in settings.model_dump()

    @pytest.mark.parametrize("kind", ["unset", "empty", "relative", "missing", "file"])
    @pytest.mark.parametrize("flag", LOCAL_ATTACHMENT_FLAGS)
    def test_invalid_root_refused_without_disclosing_it(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str, flag: str
    ) -> None:
        file = tmp_path / "private-upload-root"
        file.touch()
        roots = {
            "empty": "",
            "relative": file.name,
            "missing": str(file / "missing"),
            "file": str(file),
        }
        if kind in roots:
            monkeypatch.setenv("TRACKER_ATTACHMENTS_DIR", roots[kind])

        with pytest.raises(
            ValidationError, match="TRACKER_ATTACHMENTS_DIR"
        ) as exc_info:
            load_settings(**{flag: True})
        assert file.name not in str(exc_info.value)

    @pytest.mark.parametrize("transport", ["sse", "streamable-http"])
    @pytest.mark.parametrize("oauth", [False, True])
    @pytest.mark.parametrize("flag", LOCAL_ATTACHMENT_FLAGS)
    def test_rejected_on_a_network_transport(
        self, transport: str, oauth: bool, flag: str, tmp_path: Path
    ) -> None:
        overrides = OAUTH_SETTINGS if oauth else {}
        with pytest.raises(
            ValidationError, match="require TRANSPORT=stdio"
        ) as exc_info:
            load_settings(
                transport=transport,
                tracker_attachments_dir=tmp_path,
                **{**overrides, flag: True},
            )

        message = str(exc_info.value)
        assert flag.upper() in message
        assert f"TRANSPORT={transport}" in message

    @pytest.mark.parametrize("flag", LOCAL_ATTACHMENT_FLAGS)
    def test_provider_alone_cannot_authenticate_a_local_tool(
        self, flag: str, tmp_path: Path
    ) -> None:
        with pytest.raises(ValidationError, match="Tracker credentials"):
            Settings.model_validate(
                {
                    "tracker_org_id": "org",
                    "tracker_attachments_dir": tmp_path,
                    **OAUTH_SETTINGS,
                    flag: True,
                }
            )

    @pytest.mark.parametrize("flag", LOCAL_ATTACHMENT_FLAGS)
    def test_accepted_on_stdio_with_oauth_settings(
        self, flag: str, tmp_path: Path
    ) -> None:
        settings = load_settings(
            transport="stdio",
            tracker_attachments_dir=tmp_path,
            **{**OAUTH_SETTINGS, flag: True},
        )
        assert settings.oauth_enabled is True
        assert getattr(settings, flag) is True

    @pytest.mark.parametrize(
        "overrides",
        [
            pytest.param({"transport": "streamable-http"}, id="network-transport"),
            pytest.param(
                {"transport": "streamable-http", **OAUTH_SETTINGS}, id="oauth"
            ),
        ],
    )
    def test_remote_servers_load_without_the_flag(
        self, overrides: dict[str, Any]
    ) -> None:
        assert load_settings(**overrides).tracker_attachment_upload_enabled is False


@pytest.mark.parametrize(
    "org_ids", [{}, {"tracker_org_id": "org", "tracker_cloud_org_id": "cloud"}]
)
def test_local_tools_need_one_org_id(org_ids: dict[str, str], tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        Settings(
            tracker_token="example",
            tracker_attachment_upload_enabled=True,
            tracker_attachments_dir=tmp_path,
            tracker_org_id=org_ids.get("tracker_org_id"),
            tracker_cloud_org_id=org_ids.get("tracker_cloud_org_id"),
        )


def test_download_only_uses_the_configured_directory(tmp_path: Path) -> None:
    settings = load_settings(
        tracker_attachment_download_enabled=True, tracker_attachments_dir=tmp_path
    )
    assert settings.tracker_attachments_dir == tmp_path.resolve()
