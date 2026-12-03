"""Validate the owner and download paths used by the entities attachment API."""

import re

from yarl import URL

from mcp_tracker.tracker.custom.errors import YandexTrackerError
from mcp_tracker.tracker.proto.types.entities import EntityType

PATH_ID = re.compile(r"[A-Za-z0-9_-]+")


def entity_path(entity_type: EntityType, entity_id: str) -> str:
    if PATH_ID.fullmatch(entity_id) is None:
        raise YandexTrackerError("Pass a Tracker entity ID or shortId.")
    return f"v3/entities/{entity_type}/{entity_id}"


def entity_attachment_id(attachment_id: str) -> str:
    if PATH_ID.fullmatch(attachment_id) is None:
        raise YandexTrackerError("Pass an attachment ID returned by Tracker.")
    return attachment_id


def entity_download_url(content: str | None, base_url: URL, attachment_id: str) -> str:
    error = YandexTrackerError(
        "Tracker returned an invalid entity attachment download link."
    )
    if not content:
        raise error

    try:
        if (
            content.startswith(("/", "./", "../", "v3/attachments/"))
            or "://" in content
        ):
            url = base_url.join(URL(content))
        else:
            # Tracker also returns the API authority and path without a scheme.
            url = base_url.join(URL("//" + content))
        if (
            url.user is not None
            or url.origin() != base_url.origin()
            or url.query
            or url.fragment
        ):
            raise error
    except ValueError:
        raise error from None

    # Metadata can refer to the origin's API or to an API mounted under a prefix.
    # Validate the owning attachment, then use the URL as resolved above.
    collection = f"v3/attachments/{attachment_id}"
    parent, _, filename = url.raw_path.rpartition("/")
    if not filename or parent not in {
        "/" + collection,
        base_url.join(URL(collection)).raw_path,
    }:
        raise error
    return str(url)
