"""Synchronization planning and execution.

The planner is pure: it reads ERPNext state and produces a plan. Only the
executor writes Item documents, always with savepoints so one bad record does
not lose the rest of the batch. Nothing is ever deleted, submitted or renamed.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import frappe
from frappe.utils import get_datetime, now_datetime

from .item_mapper import get_mappings, map_item, validate_mapping_targets
from .item_validator import is_non_stock, validate_mapped_item
from .ostendo_client import (
    OstendoClient,
    OstendoConfigurationError,
    OstendoError,
)

MAX_PAGES = 200
STALE_RUNNING_HOURS = 1


def _settings():
    return frappe.get_single("Ostendo Settings")


def _api_key(settings) -> str | None:
    value = settings.get("api_key")
    if value and not settings.is_dummy_password(value):
        return value
    return settings.get_password("api_key", raise_exception=False)


def require_configured(settings) -> None:
    if not settings.get("enabled"):
        raise OstendoConfigurationError("The Ostendo integration is disabled in Ostendo Settings.")
    if not settings.get("api_base_url"):
        raise OstendoConfigurationError("API Base URL is not configured.")
    if not _api_key(settings):
        raise OstendoConfigurationError("API Key is not configured.")


def build_client(settings) -> OstendoClient:
    require_configured(settings)
    return OstendoClient(
        base_url=settings.get("api_base_url"),
        api_key=_api_key(settings) or "",
        configuration_id=int(settings.get("configuration_id") or 0),
        timeout=float(settings.get("request_timeout") or 10),
        items_endpoint=settings.get("items_endpoint") or "/api/items",
    )


def _source_active(raw: dict) -> bool:
    lowered = {str(k).lower(): v for k, v in raw.items()}
    if "Active" in raw:
        value = raw.get("Active")
    elif "active" in lowered:
        value = lowered["active"]
    elif "Status" in raw or "status" in lowered:
        value = raw.get("Status", lowered.get("status"))
        if isinstance(value, str):
            return value.strip().lower() in {"active", "1", "true", "yes", "on"}
    else:
        value = True
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "active", "on"}


def _existing_changes(item_code: str, mapped: dict) -> dict:
    doc = frappe.get_doc("Item", item_code)
    changes: dict[str, Any] = {}
    for field, value in mapped.items():
        if field == "item_code":
            continue
        if field == "barcodes":
            current = {row.barcode for row in doc.get("barcodes") or [] if row.barcode}
            wanted = {row["barcode"] for row in value or [] if row.get("barcode")}
            if current != wanted:
                changes["barcodes"] = value
            continue
        current = doc.get(field)
        if field == "disabled":
            if bool(current) != bool(value):
                changes[field] = value
        elif field == "stock_uom":
            if str(current or "").strip().lower() != str(value or "").strip().lower():
                changes[field] = value
        elif ("" if current is None else str(current)) != ("" if value is None else str(value)):
            changes[field] = value
    return changes


def build_plan(items: list[dict], settings) -> list[dict[str, Any]]:
    mappings = get_mappings(settings)
    validate_mapping_targets(mappings)
    seen: set[str] = set()
    plans: list[dict[str, Any]] = []

    for raw in items:
        if not isinstance(raw, dict):
            plans.append(
                _plan_row("", "", "Fail", "Failed", "Ostendo row is not an object.", False)
            )
            continue

        mapped, errors = map_item(raw, mappings)
        mapped, validation_errors = validate_mapped_item(
            mapped, settings, check_barcode_conflicts=True
        )
        errors.extend(validation_errors)

        code = str(mapped.get("item_code") or "").strip()
        description = str(raw.get("Description") or raw.get("description") or code or "")
        exists = bool(code) and bool(frappe.db.exists("Item", code))
        active = _source_active(raw)

        if errors:
            plans.append(_plan_row(code, description, "Fail", "Failed", "; ".join(errors), exists, mapped, raw))
            if code:
                seen.add(code)
            continue

        if code in seen:
            plans.append(
                _plan_row(
                    code,
                    description,
                    "Skip",
                    "Skipped",
                    "Duplicate ItemCode in the Ostendo batch; only the first row is processed.",
                    exists,
                    mapped,
                    raw,
                )
            )
            continue
        seen.add(code)

        if not active:
            policy = settings.get("inactive_item_policy") or "Skip"
            if policy != "Disable":
                plans.append(
                    _plan_row(
                        code,
                        description,
                        "Skip",
                        "Skipped",
                        "Inactive Ostendo item skipped (inactive policy: Skip).",
                        exists,
                        mapped,
                        raw,
                    )
                )
                continue
            mapped["disabled"] = 1

        if exists:
            changes = _existing_changes(code, mapped)
            if changes:
                plans.append(
                    _plan_row(
                        code,
                        description,
                        "Update",
                        "Pending",
                        "Existing ERPNext Item would be updated.",
                        True,
                        mapped,
                        raw,
                        changes=changes,
                    )
                )
            else:
                plans.append(
                    _plan_row(
                        code,
                        description,
                        "Skip",
                        "Skipped",
                        "No mapped field changed.",
                        True,
                        mapped,
                        raw,
                    )
                )
        else:
            plans.append(
                _plan_row(
                    code,
                    description,
                    "Create",
                    "Pending",
                    "New ERPNext Item would be created.",
                    False,
                    mapped,
                    raw,
                )
            )

    return plans


def _plan_row(
    code: str,
    description: str,
    action: str,
    status: str,
    message: str,
    exists: bool,
    mapped: dict | None = None,
    raw: dict | None = None,
    *,
    changes: dict | None = None,
) -> dict[str, Any]:
    return {
        "item_code": code,
        "description": description,
        "action": action,
        "status": status,
        "message": message,
        "existing": bool(exists),
        "mapped": mapped or {},
        "raw": raw or {},
        "changes": changes or {},
    }


def _counts(plans: list[dict]) -> dict[str, int]:
    counts = {"create": 0, "update": 0, "skip": 0, "fail": 0}
    for plan in plans:
        counts[plan["action"].lower()] += 1
    return counts


def _selected_categories(settings) -> list[str]:
    categories: list[str] = []
    seen: set[str] = set()
    for row in settings.get("category_filters") or []:
        enabled = row.get("enabled")
        if enabled is not None and not enabled:
            continue
        value = str(row.get("category") or "").strip()
        key = value.lower()
        if value and key not in seen:
            categories.append(value)
            seen.add(key)
    return categories


def _fetch_filters(settings) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if settings.get("item_scope") == "Updated Since Last Sync":
        last_sync = settings.get("last_sync_datetime")
        if last_sync:
            filters["modified_since"] = str(last_sync)
    categories = _selected_categories(settings)
    if categories:
        filters["category"] = categories
    return filters


def _fetch_items(settings) -> list[dict]:
    client = build_client(settings)
    return client.get_all_items(
        page_size=100,
        max_pages=MAX_PAGES,
        filters=_fetch_filters(settings),
    )


def preview_item_sync() -> dict[str, Any]:
    settings = _settings()
    require_configured(settings)
    try:
        items = _fetch_items(settings)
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

    try:
        plans = build_plan(items, settings)
    except OstendoError as exc:
        return {
            "mode": "DRY_RUN",
            "status": "Failed",
            "database_modified": False,
            "error": exc.as_dict(),
            "total": len(items),
            "would_create": 0,
            "would_update": 0,
            "would_skip": 0,
            "would_fail": 0,
            "records": [],
        }

    counts = _counts(plans)
    return {
        "mode": "DRY_RUN",
        "status": "Success",
        "database_modified": False,
        "configuration_id": int(settings.get("configuration_id") or 0),
        "filters": _fetch_filters(settings),
        "total": len(plans),
        "would_create": counts["create"],
        "would_update": counts["update"],
        "would_skip": counts["skip"],
        "would_fail": counts["fail"],
        "records": [_public_plan(plan) for plan in plans],
    }


def _public_plan(plan: dict) -> dict[str, Any]:
    return {
        "item_code": plan["item_code"],
        "description": plan["description"],
        "action": plan["action"],
        "status": plan["status"],
        "message": plan["message"],
        "existing": plan["existing"],
    }


def _create_log(settings, sync_type: str):
    log = frappe.get_doc(
        {
            "doctype": "Ostendo Sync Log",
            "sync_type": sync_type,
            "status": "Running",
            "configuration_id": int(settings.get("configuration_id") or 0),
            "started_at": now_datetime(),
        }
    )
    log.insert(ignore_permissions=True)
    return log


def _finalise_log(log, plans: list[dict], started: datetime, error: str | None = None) -> dict[str, int]:
    counts = _counts(plans)
    failed = counts["fail"]
    succeeded = counts["create"] + counts["update"] + counts["skip"]
    if error and not succeeded:
        status = "Failed"
    elif failed and succeeded:
        status = "Partial"
    elif failed:
        status = "Failed"
    else:
        status = "Success"

    log.status = status
    log.completed_at = now_datetime()
    log.total_records = len(plans)
    log.created_records = counts["create"]
    log.updated_records = counts["update"]
    log.skipped_records = counts["skip"]
    log.failed_records = failed
    log.error_message = error
    log.execution_details = json.dumps(
        {
            "duration_seconds": round((now_datetime() - started).total_seconds(), 3),
            "records": [_public_plan(plan) for plan in plans],
            "error": error,
        },
        default=str,
    )
    log.set("items", [])
    for plan in plans[:500]:
        log.append(
            "items",
            {
                "item_code": plan["item_code"] or "(missing)",
                "action": plan["action"],
                "status": plan["status"],
                "message": plan["message"][:1000],
            },
        )
    log.save(ignore_permissions=True)
    return counts


def _update_settings_status(status: str, message: str, watermark: datetime | None = None) -> None:
    if watermark is not None:
        frappe.db.set_single_value("Ostendo Settings", "last_sync_datetime", watermark)
    frappe.db.set_single_value("Ostendo Settings", "last_sync_status", status)
    frappe.db.set_single_value("Ostendo Settings", "last_sync_message", message[:1000])


def _create_item(mapped: dict, settings) -> str:
    payload = dict(mapped)
    payload["doctype"] = "Item"
    payload.setdefault("item_group", settings.get("default_item_group"))
    payload.setdefault("stock_uom", settings.get("default_stock_uom"))
    payload.setdefault("item_name", payload.get("item_code"))
    payload["is_stock_item"] = 0 if is_non_stock(mapped) else 1
    doc = frappe.get_doc(payload)
    doc.insert(ignore_permissions=True)
    return doc.name


def _update_item(item_code: str, changes: dict) -> None:
    doc = frappe.get_doc("Item", item_code)
    for field, value in changes.items():
        doc.set(field, value)
    doc.save(ignore_permissions=True)


def synchronize_items(sync_type: str = "Manual Sync") -> dict[str, Any]:
    settings = _settings()
    require_configured(settings)
    started = now_datetime()
    log = _create_log(settings, sync_type)
    plans: list[dict] = []

    try:
        items = _fetch_items(settings)
        plans = build_plan(items, settings)
    except OstendoError as exc:
        _finalise_log(log, plans, started, error=exc.public_message)
        _update_settings_status("Failed", exc.public_message)
        return {
            "status": "Failed",
            "sync_id": log.name,
            "error": exc.as_dict(),
            "total": 0,
            "created": 0,
            "updated": 0,
            "skipped": 0,
            "failed": 0,
            "records": [],
        }

    for plan in plans:
        if plan["action"] not in {"Create", "Update"}:
            continue
        save_point = "ostendo_" + frappe.generate_hash(length=12)
        frappe.db.savepoint(save_point)
        try:
            if plan["action"] == "Create":
                _create_item(plan["mapped"], settings)
            else:
                _update_item(plan["item_code"], plan["changes"])
        except Exception as exc:  # noqa: BLE001 - per-record isolation is intentional
            frappe.db.rollback(save_point=save_point)
            frappe.log_error(
                message=frappe.get_traceback(),
                title=f"Ostendo sync failed for {plan['item_code'] or 'unknown'}",
            )
            plan["action"] = "Fail"
            plan["status"] = "Failed"
            plan["message"] = str(exc)[:1000]
        else:
            frappe.db.release_savepoint(save_point)
            plan["status"] = "Success"
            plan["message"] = (
                "Created ERPNext Item."
                if plan["action"] == "Create"
                else "Updated mapped ERPNext Item fields."
            )

    counts = _finalise_log(log, plans, started)
    _update_settings_status(
        log.status,
        f"{log.status}: created {counts['create']}, updated {counts['update']}, "
        f"skipped {counts['skip']}, failed {counts['fail']}.",
        watermark=started if log.status == "Success" else None,
    )
    return {
        "status": log.status,
        "sync_id": log.name,
        "filters": _fetch_filters(settings),
        "total": len(plans),
        "created": counts["create"],
        "updated": counts["update"],
        "skipped": counts["skip"],
        "failed": counts["fail"],
        "execution_time_seconds": round((now_datetime() - started).total_seconds(), 3),
        "records": [_public_plan(plan) for plan in plans],
    }


def _is_due(settings) -> bool:
    frequency = (settings.get("sync_frequency") or "Daily").lower()
    interval = {"hourly": timedelta(hours=1), "daily": timedelta(days=1), "weekly": timedelta(days=7)}
    last = settings.get("last_sync_datetime")
    if not last:
        return True
    return now_datetime() - get_datetime(last) >= interval.get(frequency, timedelta(days=1))


def _has_stale_running_job() -> bool:
    running = frappe.get_all(
        "Ostendo Sync Log",
        filters={"status": "Running"},
        fields=["name", "started_at"],
        order_by="creation desc",
        limit=1,
    )
    if not running:
        return False
    started = running[0].get("started_at")
    if not started:
        return False
    return now_datetime() - get_datetime(started) < timedelta(hours=STALE_RUNNING_HOURS)


def run_scheduled_sync() -> None:
    """Hourly scheduler entry point; frequency and opt-in are checked here."""
    settings = _settings()
    if not settings.get("enabled") or not settings.get("sync_enabled"):
        return
    if not _is_due(settings) or _has_stale_running_job():
        return
    frappe.enqueue(
        "ostendo_integration.services.item_sync.synchronize_items",
        queue="long",
        timeout=1800,
        job_name="Ostendo scheduled item sync",
        sync_type="Scheduled Sync",
    )
