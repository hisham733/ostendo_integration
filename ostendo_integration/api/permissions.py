"""Central role checks for every whitelisted synchronization endpoint."""

from __future__ import annotations

import frappe
from frappe import _

SYNC_ROLES = ("System Manager", "Ostendo Integration Manager")


def require_sync_permission() -> None:
    """Raise a Frappe PermissionError unless the session may run sync work."""
    if not frappe.session.user or frappe.session.user == "Guest":
        frappe.throw(
            _("You must be signed in to use the Ostendo integration."),
            frappe.PermissionError,
        )
    user_roles = set(frappe.get_roles(frappe.session.user))
    if not user_roles.intersection(SYNC_ROLES):
        frappe.throw(
            _("Only System Manager or Ostendo Integration Manager may perform this action."),
            frappe.PermissionError,
        )


def can_sync() -> bool:
    try:
        require_sync_permission()
    except frappe.PermissionError:
        return False
    return True
