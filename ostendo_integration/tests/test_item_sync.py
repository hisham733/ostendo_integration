from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ostendo_integration.services import item_sync
from ostendo_integration.services.ostendo_client import OstendoConnectionError
from ostendo_integration.tests.helpers import (
    TEST_PREFIX,
    cleanup_sync_logs,
    cleanup_test_items,
    configure_settings,
    sample_items,
)


class TestItemSync(FrappeTestCase):
    def setUp(self):
        configure_settings()
        cleanup_test_items()
        cleanup_sync_logs()

    def tearDown(self):
        cleanup_test_items()
        cleanup_sync_logs()

    def test_dry_run_makes_no_database_changes(self):
        items = sample_items()
        item_count = frappe.db.count("Item")
        log_count = frappe.db.count("Ostendo Sync Log")
        with patch.object(item_sync, "_fetch_items", return_value=items):
            result = item_sync.preview_item_sync()

        self.assertEqual(result["mode"], "DRY_RUN")
        self.assertFalse(result["database_modified"])
        self.assertEqual(result["would_create"], 2)
        self.assertEqual(result["would_fail"], 0)
        self.assertEqual(frappe.db.count("Item"), item_count)
        self.assertEqual(frappe.db.count("Ostendo Sync Log"), log_count)
        self.assertFalse(frappe.db.exists("Item", items[0]["ItemCode"]))

    def test_fetch_filters_use_scope_and_categories(self):
        configure_settings(item_scope="Updated Since Last Sync")
        settings = frappe.get_single("Ostendo Settings")
        settings.last_sync_datetime = "2026-01-02 03:04:05"
        settings.set("category_filters", [])
        settings.append("category_filters", {"category": "RM-D", "enabled": 1})
        settings.append("category_filters", {"category": "Carton Box", "enabled": 1})
        settings.append("category_filters", {"category": "Basket", "enabled": 0})

        self.assertEqual(
            item_sync._fetch_filters(settings),
            {
                "modified_since": "2026-01-02 03:04:05",
                "category": ["RM-D", "Carton Box"],
            },
        )

    def test_fetch_items_passes_scope_and_categories_to_client(self):
        configure_settings(item_scope="Updated Since Last Sync")
        settings = frappe.get_single("Ostendo Settings")
        settings.last_sync_datetime = "2026-01-02 03:04:05"
        settings.set("category_filters", [{"category": "RM-D", "enabled": 1}])

        class DummyClient:
            def get_all_items(self, **kwargs):
                self.kwargs = kwargs
                return []

        client = DummyClient()
        with patch.object(item_sync, "build_client", return_value=client):
            self.assertEqual(item_sync._fetch_items(settings), [])

        self.assertEqual(client.kwargs["page_size"], 100)
        self.assertEqual(
            client.kwargs["filters"],
            {"modified_since": "2026-01-02 03:04:05", "category": ["RM-D"]},
        )

    def test_all_disabled_categories_is_rejected(self):
        settings = configure_settings()
        settings.append("category_filters", {"category": "RM-D", "enabled": 0})
        with self.assertRaises(frappe.ValidationError):
            settings.save(ignore_permissions=True)

    def test_failed_sync_does_not_advance_last_sync_datetime(self):
        frappe.db.set_single_value(
            "Ostendo Settings", "last_sync_datetime", "2026-01-01 00:00:00"
        )
        with patch.object(
            item_sync, "_fetch_items", side_effect=OstendoConnectionError("down")
        ):
            result = item_sync.synchronize_items()

        self.assertEqual(result["status"], "Failed")
        self.assertEqual(
            str(frappe.db.get_single_value("Ostendo Settings", "last_sync_datetime")),
            "2026-01-01 00:00:00",
        )

    def test_create_then_idempotent_second_run(self):
        items = sample_items()
        with patch.object(item_sync, "_fetch_items", return_value=items):
            first = item_sync.synchronize_items()
        self.assertEqual(first["status"], "Success")
        self.assertEqual(first["created"], 2)
        self.assertEqual(first["updated"], 0)
        self.assertEqual(first["failed"], 0)

        item = frappe.get_doc("Item", items[0]["ItemCode"])
        self.assertEqual(item.item_name, "Test Serai Powder")
        self.assertEqual(item.stock_uom, "KG")
        self.assertEqual(item.custom_ostendo_item_type, "Raw Material")
        self.assertEqual([row.barcode for row in item.barcodes], ["9559990000015"])

        with patch.object(item_sync, "_fetch_items", return_value=items):
            second = item_sync.synchronize_items()
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["updated"], 0)
        self.assertEqual(second["skipped"], 2)

    def test_update_changes_mapped_fields_only(self):
        items = sample_items()
        with patch.object(item_sync, "_fetch_items", return_value=items):
            item_sync.synchronize_items()

        changed = sample_items()
        changed[0]["Description"] = "Test Serai Powder Renamed"
        with patch.object(item_sync, "_fetch_items", return_value=changed):
            result = item_sync.synchronize_items()

        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["skipped"], 1)
        item = frappe.get_doc("Item", changed[0]["ItemCode"])
        self.assertEqual(item.item_name, "Test Serai Powder Renamed")
        self.assertEqual(item.name, changed[0]["ItemCode"])
        self.assertEqual(item.stock_uom, "KG")

    def test_uom_comparison_is_case_insensitive(self):
        code = f"{TEST_PREFIX}UOM1"
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": code,
                "item_name": code,
                "stock_uom": "PCS",
                "item_group": "Products",
                "is_stock_item": 1,
            }
        ).insert(ignore_permissions=True)
        changes = item_sync._existing_changes(code, {"stock_uom": "Pcs"})
        self.assertEqual(changes, {})

    def test_duplicate_item_code_is_prevented(self):
        items = [sample_items()[0], sample_items()[0]]
        with patch.object(item_sync, "_fetch_items", return_value=items):
            preview = item_sync.preview_item_sync()
            result = item_sync.synchronize_items()

        self.assertEqual(preview["would_create"], 1)
        self.assertEqual(preview["would_skip"], 1)
        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(
            frappe.db.count("Item", {"item_code": items[0]["ItemCode"]}), 1
        )

    def test_inactive_item_is_skipped_by_default(self):
        items = [sample_items()[0]]
        items[0]["Active"] = False
        with patch.object(item_sync, "_fetch_items", return_value=items):
            preview = item_sync.preview_item_sync()
            result = item_sync.synchronize_items()

        self.assertEqual(preview["would_skip"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertFalse(frappe.db.exists("Item", items[0]["ItemCode"]))

    def test_status_field_marks_item_inactive(self):
        items = [
            {
                "ItemCode": f"{TEST_PREFIX}STATUS1",
                "Description": "Status inactive",
                "BaseUnit": "KG",
                "Status": "Inactive",
            }
        ]
        with patch.object(item_sync, "_fetch_items", return_value=items):
            result = item_sync.synchronize_items()
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["created"], 0)

    def test_inactive_item_can_be_disabled_when_configured(self):
        configure_settings(inactive_item_policy="Disable")
        items = [sample_items()[0]]
        items[0]["Active"] = False
        with patch.object(item_sync, "_fetch_items", return_value=items):
            result = item_sync.synchronize_items()

        self.assertEqual(result["created"], 1)
        self.assertEqual(frappe.db.get_value("Item", items[0]["ItemCode"], "disabled"), 1)

    def test_invalid_record_is_logged_as_failed(self):
        items = [{"Description": "No code", "BaseUnit": "KG", "Active": True}]
        with patch.object(item_sync, "_fetch_items", return_value=items):
            result = item_sync.synchronize_items()

        self.assertEqual(result["failed"], 1)
        log = frappe.get_doc("Ostendo Sync Log", result["sync_id"])
        self.assertEqual(log.failed_records, 1)
        self.assertEqual(log.status, "Failed")
        self.assertIn("ItemCode", log.items[0].message)

    def test_sync_log_never_contains_api_key(self):
        items = sample_items()
        with patch.object(item_sync, "_fetch_items", return_value=items):
            result = item_sync.synchronize_items()
        log = frappe.get_doc("Ostendo Sync Log", result["sync_id"])
        blob = (log.execution_details or "") + (log.error_message or "")
        self.assertNotIn("LOCAL_TEST_KEY", blob)
        self.assertNotIn("api_key", blob.lower())
