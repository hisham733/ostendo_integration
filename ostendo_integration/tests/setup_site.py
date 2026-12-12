"""Create the minimal ERPNext masters this lab needs on the dedicated test site.

Only run this on the disposable test site, never on a production site.
"""

from __future__ import annotations

import frappe

UOMS = [
    "Nos",
    "KG",
    "Kg",
    "L",
    "PCS",
    "Pcs",
    "Unit",
    "BTL",
    "Btl",
    "ROLL",
    "G",
    "ML",
    "BOX",
    "PACK",
    "Bag",
    "Ctn",
    "Tin",
]


def _ensure_uoms() -> None:
    for uom in UOMS:
        if not frappe.db.exists("UOM", uom):
            frappe.get_doc(
                {
                    "doctype": "UOM",
                    "uom_name": uom,
                    "enabled": 1,
                    "must_be_whole_number": 0 if uom in {"KG", "L", "G", "ML"} else 1,
                }
            ).insert(ignore_permissions=True)


def _ensure_item_groups() -> None:
    if not frappe.db.exists("Item Group", "All Item Groups"):
        frappe.get_doc(
            {"doctype": "Item Group", "item_group_name": "All Item Groups", "is_group": 1}
        ).insert(ignore_permissions=True)
    if not frappe.db.exists("Item Group", "Products"):
        frappe.get_doc(
            {
                "doctype": "Item Group",
                "item_group_name": "Products",
                "parent_item_group": "All Item Groups",
                "is_group": 0,
            }
        ).insert(ignore_permissions=True)


def run() -> dict:
    _ensure_uoms()
    _ensure_item_groups()
    frappe.db.commit()
    return {
        "uoms": frappe.get_all("UOM", pluck="name"),
        "item_groups": frappe.get_all("Item Group", pluck="name"),
    }
