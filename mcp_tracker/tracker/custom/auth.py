from mcp_tracker.tracker.custom.errors import TrackerAuthConfigError


def resolve_organization(
    *sources: tuple[str | None, str | None],
) -> tuple[str | None, str | None]:
    """Select (org_id, cloud_org_id) from the highest-priority source with an ID."""
    for org_id, cloud_org_id in sources:
        org_id = org_id.strip() if org_id else None
        cloud_org_id = cloud_org_id.strip() if cloud_org_id else None
        if org_id and cloud_org_id:
            raise TrackerAuthConfigError(
                "Only one of org_id or cloud_org_id should be provided."
            )
        if org_id or cloud_org_id:
            return org_id or None, cloud_org_id or None
    return None, None
