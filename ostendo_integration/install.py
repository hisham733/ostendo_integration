"""Idempotent installation hooks for the Ostendo Integration app."""

from __future__ import annotations

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

INTEGRATION_ROLE = "Ostendo Integration Manager"


def ensure_custom_fields() -> None:
    """Add the Ostendo-specific Item field without touching unrelated fields."""
    if not frappe.db.exists(
        "Custom Field", {"dt": "Item", "fieldname": "custom_ostendo_item_type"}
    ):
        create_custom_field(
            "Item",
            {
                "fieldname": "custom_ostendo_item_type",
                "label": "Ostendo Item Type",
                "fieldtype": "Data",
                "insert_after": "item_group",
                "read_only": 1,
                "no_copy": 1,
                "description": "Item type imported from the Ostendo simulator.",
            },
        )


def ensure_integration_role() -> None:
    if not frappe.db.exists("Role", INTEGRATION_ROLE):
        frappe.get_doc(
            {
                "doctype": "Role",
                "role_name": INTEGRATION_ROLE,
                "desk_access": 1,
                "description": "May run Ostendo connection and synchronization actions.",
            }
        ).insert(ignore_permissions=True)


def ensure_default_mappings() -> None:
    from ostendo_integration.services.item_mapper import DEFAULT_MAPPINGS

    settings = frappe.get_single("Ostendo Settings")
    if settings.get("mappings"):
        return
    for mapping in DEFAULT_MAPPINGS:
        settings.append("mappings", mapping)
    # ignore mandatory validation: a fresh install has no API key yet.
    settings.flags.ignore_mandatory = True
    settings.flags.ignore_validate = True
    settings.flags.ignore_links = True
    settings.save(ignore_permissions=True)


def after_install() -> None:
    ensure_custom_fields()
    ensure_integration_role()
    ensure_default_mappings()


def after_migrate() -> None:
    ensure_custom_fields()
    ensure_integration_role()
    ensure_default_mappings()
