"""Configurable field mapping between Ostendo items and ERPNext Item fields.

Mapping data is pure; it never writes documents. ``validate_mapping_targets`` is
the only function that reads Frappe metadata, and it fails loudly with a clear
list of missing Item fields instead of assuming they exist.
"""

from __future__ import annotations

from typing import Any, Iterable

import frappe

from .ostendo_client import OstendoConfigurationError

DEFAULT_MAPPINGS: list[dict[str, Any]] = [
    {
        "ostendo_field": "ItemCode",
        "erpnext_field": "item_code",
        "required": 1,
        "enabled": 1,
        "transform": "none",
        "default_value": None,
    },
    {
        "ostendo_field": "Description",
        "erpnext_field": "item_name",
        "required": 0,
        "enabled": 1,
        "transform": "none",
        "default_value": None,
    },
    {
        "ostendo_field": "BaseUnit",
        "erpnext_field": "stock_uom",
        "required": 0,
        "enabled": 1,
        "transform": "none",
        "default_value": None,
    },
    {
        "ostendo_field": "Barcode",
        "erpnext_field": "barcodes",
        "required": 0,
        "enabled": 1,
        "transform": "none",
        "default_value": None,
    },
    {
        "ostendo_field": "Active",
        "erpnext_field": "disabled",
        "required": 0,
        "enabled": 1,
        "transform": "invert_boolean",
        "default_value": None,
    },
    {
        "ostendo_field": "ItemType",
        "erpnext_field": "custom_ostendo_item_type",
        "required": 0,
        "enabled": 1,
        "transform": "none",
        "default_value": None,
    },
]

SPECIAL_TARGETS = {"barcodes"}
PRIMARY_TARGET = "item_code"
MISSING = object()

# Real Ostendo exports use spaced headers and different names for the same
# concepts. Match on a normalised name first, then fall back to these aliases.
SOURCE_ALIASES: dict[str, tuple[str, ...]] = {
    "baseunit": ("unit",),
    "itemtype": ("category",),
    "active": ("status",),
}


def _normalise_field(name: Any) -> str:
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def _row_value(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    return row.get(key) if hasattr(row, "get") else getattr(row, key, default)


def get_mappings(settings: Any) -> list[dict[str, Any]]:
    rows = settings.get("mappings") or []
    if not rows:
        return [dict(row) for row in DEFAULT_MAPPINGS]
    return [
        {
            "ostendo_field": _row_value(row, "ostendo_field"),
            "erpnext_field": _row_value(row, "erpnext_field"),
            "required": bool(_row_value(row, "required", 0)),
            "enabled": bool(_row_value(row, "enabled", 1)),
            "transform": _row_value(row, "transform", "none") or "none",
            "default_value": _row_value(row, "default_value"),
        }
        for row in rows
    ]


def validate_mapping_targets(mappings: Iterable[dict[str, Any]]) -> None:
    meta = frappe.get_meta("Item")
    missing: list[str] = []
    destinations: set[str] = set()
    for mapping in mappings:
        if not mapping.get("enabled", True):
            continue
        destination = (mapping.get("erpnext_field") or "").strip()
        source = (mapping.get("ostendo_field") or "").strip()
        if not destination or not source:
            raise OstendoConfigurationError("Every enabled mapping needs both field names.")
        destinations.add(destination)
        if destination in SPECIAL_TARGETS:
            continue
        if not meta.has_field(destination):
            missing.append(destination)
    if PRIMARY_TARGET not in destinations:
        raise OstendoConfigurationError(
            "A mapping to 'item_code' is required as the matching key."
        )
    if missing:
        raise OstendoConfigurationError(
            "These ERPNext Item fields do not exist: " + ", ".join(sorted(set(missing)))
        )


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "active", "on"}
    return False


def _barcode_rows(value: Any) -> list[dict[str, str]]:
    if value in (None, ""):
        return []
    values = value if isinstance(value, (list, tuple)) else [value]
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in values:
        barcode = str(entry).strip()
        if not barcode or barcode in seen:
            continue
        seen.add(barcode)
        rows.append({"barcode": barcode, "barcode_type": "EAN"})
    return rows


def map_item(raw: dict[str, Any], mappings: Iterable[dict[str, Any]]) -> tuple[dict, list[str]]:
    if not isinstance(raw, dict):
        return {}, ["Ostendo item is not an object."]

    lookup = {_normalise_field(key): value for key, value in raw.items()}
    mapped: dict[str, Any] = {}
    errors: list[str] = []

    for mapping in mappings:
        if not mapping.get("enabled", True):
            continue
        source = (mapping.get("ostendo_field") or "").strip()
        destination = (mapping.get("erpnext_field") or "").strip()
        if not source or not destination:
            errors.append("Mapping has an empty source or destination field.")
            continue

        value = lookup.get(_normalise_field(source), MISSING)
        if value is MISSING:
            for alias in SOURCE_ALIASES.get(_normalise_field(source), ()):
                value = lookup.get(_normalise_field(alias), MISSING)
                if value is not MISSING:
                    break
        if value is MISSING:
            value = None
        if value in (None, ""):
            default = mapping.get("default_value")
            if default not in (None, ""):
                value = default
            elif mapping.get("required"):
                errors.append(f"Missing required Ostendo field '{source}'.")
                continue
            else:
                continue

        transform = mapping.get("transform") or "none"
        if transform == "invert_boolean":
            value = not _coerce_bool(value)
        elif transform != "none":
            errors.append(f"Unsupported transform '{transform}' for '{destination}'.")
            continue

        if destination in SPECIAL_TARGETS:
            mapped[destination] = _barcode_rows(value)
            continue

        if destination == PRIMARY_TARGET:
            value = str(value).strip()
            if not value:
                errors.append("ItemCode is empty after trimming.")
                continue
        mapped[destination] = value

    return mapped, errors
