"""Validation of mapped Ostendo items before any ERPNext write happens."""

from __future__ import annotations

from typing import Any

import frappe


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def validate_mapped_item(
    mapped: dict[str, Any],
    settings: Any,
    *,
    check_barcode_conflicts: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    mapped = dict(mapped)

    code = str(mapped.get("item_code") or "").strip()
    if not code:
        errors.append("item_code is required.")
    elif len(code) > 140:
        errors.append("item_code exceeds 140 characters.")
    else:
        mapped["item_code"] = code

    name = str(mapped.get("item_name") or "").strip()
    mapped["item_name"] = name or code

    uom = str(mapped.get("stock_uom") or "").strip()
    if not uom:
        uom = str(settings.get("default_stock_uom") or "").strip()
    if not uom:
        errors.append("stock_uom is required and no default Stock UOM is configured.")
    elif not frappe.db.exists("UOM", uom):
        errors.append(f"Stock UOM '{uom}' does not exist in ERPNext.")
    else:
        mapped["stock_uom"] = uom

    item_group = str(settings.get("default_item_group") or "").strip()
    if not item_group:
        errors.append("A Default Item Group must be configured.")
    elif not frappe.db.exists("Item Group", item_group):
        errors.append(f"Item Group '{item_group}' does not exist in ERPNext.")

    if "disabled" in mapped:
        mapped["disabled"] = 1 if _coerce_bool(mapped["disabled"]) else 0

    barcodes = mapped.get("barcodes")
    if barcodes is not None:
        if not isinstance(barcodes, list):
            errors.append("barcodes must be a list of barcode objects.")
            barcodes = []
        cleaned: list[dict[str, str]] = []
        seen: set[str] = set()
        for row in barcodes:
            barcode = str(row.get("barcode") if isinstance(row, dict) else row or "").strip()
            if not barcode:
                errors.append("An empty barcode was provided.")
                continue
            if barcode in seen:
                continue
            seen.add(barcode)
            if settings.get("validate_barcode") and not _valid_barcode(barcode):
                errors.append(f"Barcode '{barcode}' must be 8-14 digits.")
                continue
            cleaned.append({"barcode": barcode, "barcode_type": "EAN"})
        mapped["barcodes"] = cleaned

        if check_barcode_conflicts and code and cleaned:
            for row in cleaned:
                owner = frappe.db.get_value("Item Barcode", {"barcode": row["barcode"]}, "parent")
                if owner and owner != code:
                    errors.append(
                        f"Barcode '{row['barcode']}' already belongs to ERPNext Item '{owner}'."
                    )

    return mapped, errors


def _valid_barcode(barcode: str) -> bool:
    return barcode.isdigit() and 8 <= len(barcode) <= 14


def is_non_stock(mapped: dict[str, Any]) -> bool:
    item_type = str(mapped.get("custom_ostendo_item_type") or "").strip().lower()
    return item_type in {"non-stock", "non stock", "service"}
