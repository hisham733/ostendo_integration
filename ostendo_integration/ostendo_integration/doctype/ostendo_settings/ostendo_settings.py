from __future__ import annotations

from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.model.document import Document

from ostendo_integration.services.item_mapper import DEFAULT_MAPPINGS

MIN_TIMEOUT = 1
MAX_TIMEOUT = 120


class OstendoSettings(Document):
    def validate(self) -> None:
        self._normalise_and_validate_connection()
        self._validate_defaults()
        self._validate_filters()
        self._validate_mappings()

    def get_api_key(self) -> str | None:
        """Return the decrypted API key without ever exposing it to callers' logs."""
        stored = self.get("api_key")
        if stored and not self.is_dummy_password(stored):
            return stored
        return self.get_password("api_key", raise_exception=False)

    def _normalise_and_validate_connection(self) -> None:
        if self.api_base_url:
            self.api_base_url = self.api_base_url.strip().rstrip("/")
            parsed = urlparse(self.api_base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                frappe.throw(_("API Base URL must be a valid http(s) URL."))
            if parsed.username or parsed.password:
                frappe.throw(_("API Base URL must not contain embedded credentials."))

        if self.items_endpoint:
            endpoint = self.items_endpoint.strip()
            if not endpoint.startswith("/"):
                endpoint = "/" + endpoint
            self.items_endpoint = endpoint

        if self.request_timeout is None:
            self.request_timeout = 10
        if not (MIN_TIMEOUT <= int(self.request_timeout) <= MAX_TIMEOUT):
            frappe.throw(
                _("Request Timeout must be between {0} and {1} seconds.").format(
                    MIN_TIMEOUT, MAX_TIMEOUT
                )
            )

        if self.configuration_id is None or int(self.configuration_id) < 0:
            frappe.throw(_("Configuration ID must be zero or a positive integer."))

        if self.enabled:
            if not self.api_base_url:
                frappe.throw(_("API Base URL is required when the integration is enabled."))
            if not self.get_api_key():
                frappe.throw(_("API Key is required when the integration is enabled."))
        if self.api_base_url and self.api_base_url.startswith("https://127.0.0.1"):
            frappe.throw(_("Use http:// for the local simulator; it does not serve TLS."))

    def _validate_defaults(self) -> None:
        for fieldname, doctype, label in (
            ("default_item_group", "Item Group", _("Default Item Group")),
            ("default_stock_uom", "UOM", _("Default Stock UOM")),
            ("default_company", "Company", _("Default Company")),
        ):
            value = self.get(fieldname)
            if value and not frappe.db.exists(doctype, value):
                frappe.throw(_("{0} '{1}' does not exist.").format(label, value))

    def _validate_filters(self) -> None:
        scope = self.get("item_scope") or "All Items"
        if scope not in {"All Items", "Updated Since Last Sync"}:
            frappe.throw(_("Item Fetch Scope must be 'All Items' or 'Updated Since Last Sync'."))
        self.item_scope = scope

        rows = self.get("category_filters") or []
        seen: set[str] = set()
        active = 0
        for row in rows:
            enabled = row.get("enabled")
            if enabled is not None and not enabled:
                continue
            active += 1
            row.category = (row.category or "").strip()
            if not row.category:
                frappe.throw(_("Category Filters cannot contain an empty category."))
            key = row.category.lower()
            if key in seen:
                frappe.throw(_("Category '{0}' is selected more than once.").format(row.category))
            seen.add(key)
        if rows and not active:
            frappe.throw(
                _("Tick at least one category, or remove all rows to fetch every category.")
            )

    def _validate_mappings(self) -> None:
        mappings = self.get("mappings") or []
        if not mappings:
            return
        seen_destinations: dict[str, str] = {}
        for row in mappings:
            if not row.enabled:
                continue
            if not row.ostendo_field or not row.erpnext_field:
                frappe.throw(_("Every enabled mapping needs both an Ostendo and an ERPNext field."))
            destination = row.erpnext_field.strip()
            if destination in seen_destinations:
                frappe.throw(
                    _("ERPNext field '{0}' is mapped more than once.").format(destination)
                )
            seen_destinations[destination] = row.ostendo_field
            if row.transform not in {"none", "invert_boolean"}:
                frappe.throw(
                    _("Unsupported transform '{0}' on mapping {1}.").format(
                        row.transform, destination
                    )
                )

    def onload(self) -> None:
        # Provide a harmless placeholder list so the Desk form never needs the key.
        if not self.get("mappings"):
            self.set("mappings", [dict(row) for row in DEFAULT_MAPPINGS])


def get_api_key(settings: "OstendoSettings | None" = None) -> str | None:
    settings = settings or frappe.get_single("Ostendo Settings")
    return settings.get_api_key()
