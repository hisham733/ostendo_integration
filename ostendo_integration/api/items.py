from __future__ import annotations

import frappe

from ..services.item_sync import build_client, require_configured
from ..services.ostendo_client import OstendoError
from .permissions import require_sync_permission


def _parse_active(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    lowered = str(value).strip().lower()
    if lowered in {"true", "1", "yes", "active"}:
        return True
    if lowered in {"false", "0", "no", "inactive"}:
        return False
    return None


@frappe.whitelist(methods=["POST"])
def fetch_ostendo_items(
    limit: int = 100,
    offset: int = 0,
    search: str | None = None,
    active=None,
) -> dict:
    """Read a page of items from Ostendo without touching ERPNext documents."""
    require_sync_permission()
    settings = frappe.get_single("Ostendo Settings")
    require_configured(settings)
    try:
        client = build_client(settings)
        page = client.get_items(
            filters={"search": search, "active": _parse_active(active)},
            limit=max(1, min(int(limit or 100), 500)),
            offset=max(0, int(offset or 0)),
        )
        return {
            "configuration_id": int(settings.get("configuration_id") or 0),
            "items": page["items"],
            "total": page["total"],
            "limit": page["limit"],
            "offset": page["offset"],
        }
    except OstendoError as exc:
        frappe.throw(exc.public_message)
    return {}


@frappe.whitelist(methods=["GET", "POST"])
def fetch_ostendo_categories() -> dict:
    """Return the distinct Category values visible in the configured dataset."""
    require_sync_permission()
    settings = frappe.get_single("Ostendo Settings")
    require_configured(settings)
    try:
        categories = build_client(settings).get_categories()
    except OstendoError as exc:
        frappe.throw(exc.public_message)
    return {
        "configuration_id": int(settings.get("configuration_id") or 0),
        "categories": categories,
        "total": len(categories),
    }


@frappe.whitelist(methods=["POST"])
def fetch_ostendo_item(item_code: str) -> dict:
    require_sync_permission()
    settings = frappe.get_single("Ostendo Settings")
    require_configured(settings)
    try:
        item = build_client(settings).get_item(item_code)
    except OstendoError as exc:
        frappe.throw(exc.public_message)
    if item is None:
        frappe.throw(f"Ostendo item '{item_code}' was not found.")
    return item
