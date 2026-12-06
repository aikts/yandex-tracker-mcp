from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from aiocache import Cache
from aiocache.serializers import PickleSerializer
from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        str_strip_whitespace=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    host: str = "0.0.0.0"
    port: int = 8000
    transport: Literal["stdio", "sse", "streamable-http"] = "stdio"
    mcp_http_json_response: bool = True
    mcp_request_state_key: SecretStr | None = Field(
        default=None,
        min_length=32,
        repr=False,
        exclude=True,
        description="Shared secret for MCP request confirmations across server instances. "
        "Defaults to a temporary key per instance.",
    )
    tracker_api_base_url: str = "https://api.tracker.yandex.net"
    # Total per-request budget for a Tracker API call. Deep pagination and wide
    # queries are the slow cases; raise this rather than let them time out.
    tracker_api_timeout: float = 10.0
    tracker_token: str | None = None
    tracker_iam_token: str | None = None
    tracker_cloud_org_id: str | None = None
    tracker_org_id: str | None = None
    # Both queue lists are normalised on load: a set of upper-cased keys, so a
    # check is one hash lookup and the casing of the environment variable stops
    # mattering. See `decode_queue_keys` below.
    tracker_limit_queues: Annotated[set[str] | None, NoDecode] = None
    tracker_read_only: bool = False
    tracker_read_only_queues: Annotated[set[str] | None, NoDecode] = None
    # Project/portfolio/goal tools are opt-in: they add a large tool manifest and
    # are not subject to the queue restrictions (an entity has no single queue).
    tracker_entities_enabled: bool = False

    # Attachments
    tracker_attachments_dir: Path | None = Field(default=None, repr=False, exclude=True)
    tracker_attachment_upload_enabled: bool = False
    # Uploads have a separate budget because the request includes streaming the file.
    tracker_attachment_upload_timeout: float = Field(
        default=300.0, gt=0, allow_inf_nan=False
    )
    tracker_attachment_download_enabled: bool = False
    tracker_attachment_download_timeout: float = Field(
        default=300.0, gt=0, allow_inf_nan=False
    )
    tracker_attachment_download_max_bytes: int = Field(default=128 * 1024 * 1024, gt=0)
    tracker_attachment_inline_max_bytes: int = Field(default=1024 * 1024, gt=0)

    tracker_sa_key_id: str | None = None
    tracker_sa_service_account_id: str | None = None
    tracker_sa_private_key: str | None = None

    redis_endpoint: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = None
    redis_pool_max_size: int = 10

    tools_cache_enabled: bool = False
    tools_cache_redis_ttl: int | None = 3600

    oauth_enabled: bool = False
    oauth_store: Literal["redis", "memory"] = "memory"
    oauth_server_url: AnyHttpUrl = AnyHttpUrl("https://oauth.yandex.ru")
    oauth_use_scopes: bool = True
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_token_type: Literal["Bearer", "OAuth"] | None = None
    mcp_server_public_url: AnyHttpUrl | None = None
    # Comma-separated base64-encoded 32-byte keys for OAuth token encryption
    # First key encrypts, all keys decrypt (enables key rotation)
    oauth_encryption_keys: str | None = None

    @model_validator(mode="after")
    def validate_settings(self):
        if self.oauth_enabled:
            if not self.oauth_client_id or not self.oauth_client_secret:
                raise ValueError(
                    "client_id and client_secret must be set when oauth_enabled is True"
                )
            if not self.oauth_server_url:
                raise ValueError(
                    "auth_server_url must be set when oauth_enabled is True"
                )
            if not self.mcp_server_public_url:
                raise ValueError("server_url must be set when oauth_enabled is True")

        local_files = (
            self.transport == "stdio"
            and not self.tracker_read_only
            and (
                self.tracker_attachment_upload_enabled
                or self.tracker_attachment_download_enabled
            )
        )
        service_account_ready = all(
            (
                self.tracker_sa_key_id,
                self.tracker_sa_service_account_id,
                self.tracker_sa_private_key,
            )
        )
        if (not self.oauth_enabled or local_files) and not (
            self.tracker_token or self.tracker_iam_token or service_account_ready
        ):
            raise ValueError(
                "Tracker credentials are required: set TRACKER_TOKEN, TRACKER_IAM_TOKEN "
                "or complete TRACKER_SA_* credentials."
            )
        if local_files and bool(self.tracker_org_id) == bool(self.tracker_cloud_org_id):
            raise ValueError(
                "Local attachment tools require exactly one of TRACKER_ORG_ID and TRACKER_CLOUD_ORG_ID."
            )

        return self

    @field_validator("tracker_attachments_dir", mode="before")
    @classmethod
    def empty_attachments_dir(cls, value: Any) -> Any:
        return None if value == "" else value

    @model_validator(mode="after")
    def validate_local_attachments(self) -> Self:
        if not (
            self.tracker_attachment_upload_enabled
            or self.tracker_attachment_download_enabled
        ):
            return self

        if self.transport != "stdio":
            raise ValueError(
                "Local attachment tools (TRACKER_ATTACHMENT_UPLOAD_ENABLED or "
                "TRACKER_ATTACHMENT_DOWNLOAD_ENABLED) require TRANSPORT=stdio "
                f"(got TRANSPORT={self.transport})."
            )

        try:
            root = self.tracker_attachments_dir
            if root is not None:
                root = root.expanduser()
                if root.is_absolute():
                    root = root.resolve(strict=True)
                    if root.is_dir():
                        self.tracker_attachments_dir = root
                        return self
        except (OSError, RuntimeError, ValueError):
            pass

        raise ValueError(
            "TRACKER_ATTACHMENTS_DIR must name an existing absolute directory."
        )

    @field_validator("tracker_limit_queues", "tracker_read_only_queues", mode="before")
    @classmethod
    def decode_queue_keys(cls, v: Any) -> set[str] | None:
        """Parse a queue allow-list into a set of upper-cased keys.

        Upper-casing here rather than at every comparison is what makes the
        casing of the environment variable irrelevant: Tracker's queue keys are
        upper-case but the variable is written by hand, and comparing both sides
        as spelled turned a mis-cased entry into a silently wrong policy rather
        than an error (`TRACKER_LIMIT_QUEUES=dev` locked out `DEV` along with
        every other queue). A set also keeps the check a hash lookup, so a long
        allow-list costs a listing tool nothing per row.
        """
        if v is None:
            return None

        if isinstance(v, str):
            keys: Iterable[str] = v.split(",")
        elif isinstance(v, (list, set, tuple, frozenset)):
            keys = v
        else:
            raise TypeError(f"Expected str, list, set or None, got {type(v)}")

        return {key.strip().upper() for key in keys if key.strip()}

    def cache_kwargs(self) -> dict[str, Any]:
        return {
            "cache": Cache.REDIS,
            "endpoint": self.redis_endpoint,
            "port": self.redis_port,
            "db": self.redis_db,
            "password": self.redis_password,
            "pool_max_size": self.redis_pool_max_size,
            "serializer": PickleSerializer(),
            "noself": True,
            "ttl": self.tools_cache_redis_ttl,
        }
