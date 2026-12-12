from __future__ import annotations

import frappe

from ..services.item_sync import build_client, require_configured
from ..services.ostendo_client import OstendoError
from .permissions import can_sync, require_sync_permission


@frappe.whitelist(methods=["POST"])
def test_connection() -> dict:
    require_sync_permission()
    settings = frappe.get_single("Ostendo Settings")
    try:
        require_configured(settings)
        client = build_client(settings)
        result = client.test_connection()
        result["api_base_url"] = settings.get("api_base_url")
        return result
    except OstendoError as exc:
        return {
            "connected": False,
            "api_base_url": settings.get("api_base_url"),
            "error": exc.as_dict(),
        }


@frappe.whitelist(methods=["GET", "POST"])
def get_dashboard() -> dict:
    require_sync_permission()
    settings = frappe.get_single("Ostendo Settings")
    latest = frappe.get_all(
        "Ostendo Sync Log",
        fields=[
            "name",
            "sync_id",
            "sync_type",
            "status",
            "configuration_id",
            "started_at",
            "completed_at",
            "total_records",
            "created_records",
            "updated_records",
            "skipped_records",
            "failed_records",
            "error_message",
            "creation",
        ],
        order_by="creation desc",
        limit=1,
    )
    return {
        "can_sync": can_sync(),
        "settings": {
            "enabled": bool(settings.get("enabled")),
            "api_base_url": settings.get("api_base_url"),
            "configuration_id": settings.get("configuration_id"),
            "request_timeout": settings.get("request_timeout"),
            "items_endpoint": settings.get("items_endpoint"),
            "default_item_group": settings.get("default_item_group"),
            "default_stock_uom": settings.get("default_stock_uom"),
            "sync_enabled": bool(settings.get("sync_enabled")),
            "sync_frequency": settings.get("sync_frequency"),
            "inactive_item_policy": settings.get("inactive_item_policy"),
            "last_sync_datetime": settings.get("last_sync_datetime"),
            "last_sync_status": settings.get("last_sync_status"),
            "last_sync_message": settings.get("last_sync_message"),
            "mapping_count": len(settings.get("mappings") or []),
        },
        "latest_sync": latest[0] if latest else None,
    }
