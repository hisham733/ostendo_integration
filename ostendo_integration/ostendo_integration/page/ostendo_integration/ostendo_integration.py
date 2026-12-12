from __future__ import annotations

import frappe

from ostendo_integration.api.permissions import can_sync


def get_context(context):
    if not can_sync():
        frappe.throw("Not permitted", frappe.PermissionError)
    context.no_cache = 1
    return context
