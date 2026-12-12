from __future__ import annotations

import frappe

from ..services import item_sync
from ..services.ostendo_client import OstendoError
from .permissions import require_sync_permission


@frappe.whitelist(methods=["POST"])
def preview_item_sync() -> dict:
    """Dry run: fetch, map, validate and plan without any ERPNext write."""
    require_sync_permission()
    try:
        return item_sync.preview_item_sync()
    except OstendoError as exc:
        return {
            "mode": "DRY_RUN",
            "status": "Failed",
            "database_modified": False,
            "error": exc.as_dict(),
            "total": 0,
            "would_create": 0,
            "would_update": 0,
            "would_skip": 0,
            "would_fail": 0,
            "records": [],
        }


@frappe.whitelist(methods=["POST"])
def synchronize_items() -> dict:
    require_sync_permission()
    try:
        return item_sync.synchronize_items(sync_type="Manual Sync")
    except OstendoError as exc:
        return {"status": "Failed", "error": exc.as_dict(), "records": []}


@frappe.whitelist(methods=["GET", "POST"])
def get_sync_status(sync_id: str | None = None) -> dict:
    require_sync_permission()
    if sync_id:
        if not frappe.db.exists("Ostendo Sync Log", sync_id):
            frappe.throw(f"Sync log '{sync_id}' was not found.")
        doc = frappe.get_doc("Ostendo Sync Log", sync_id)
    else:
        name = frappe.get_all(
            "Ostendo Sync Log", pluck="name", order_by="creation desc", limit=1
        )
        if not name:
            return {"log": None}
        doc = frappe.get_doc("Ostendo Sync Log", name[0])

    return {
        "log": {
            "name": doc.name,
            "sync_id": doc.get("sync_id"),
            "sync_type": doc.get("sync_type"),
            "status": doc.get("status"),
            "configuration_id": doc.get("configuration_id"),
            "started_at": doc.get("started_at"),
            "completed_at": doc.get("completed_at"),
            "total_records": doc.get("total_records"),
            "created_records": doc.get("created_records"),
            "updated_records": doc.get("updated_records"),
            "skipped_records": doc.get("skipped_records"),
            "failed_records": doc.get("failed_records"),
            "error_message": doc.get("error_message"),
            "items": [
                {
                    "item_code": row.item_code,
                    "action": row.action,
                    "status": row.status,
                    "message": row.message,
                }
                for row in doc.get("items") or []
            ],
        }
    }
