from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ostendo_integration.api import connection, sync
from ostendo_integration.api.permissions import can_sync
from ostendo_integration.services import item_sync
from ostendo_integration.services.ostendo_client import (
    OstendoConfigurationError,
    OstendoTimeoutError,
)
from ostendo_integration.tests.helpers import (
    cleanup_sync_logs,
    cleanup_test_items,
    configure_settings,
)


class TestErrorHandling(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        configure_settings()
        cleanup_test_items()
        cleanup_sync_logs()

    def tearDown(self):
        frappe.set_user("Administrator")
        cleanup_test_items()
        cleanup_sync_logs()

    def test_disabled_integration_is_reported(self):
        configure_settings(enabled=0)
        settings = frappe.get_single("Ostendo Settings")
        with self.assertRaises(OstendoConfigurationError):
            item_sync.require_configured(settings)

    def test_preview_returns_failed_without_writing_when_transport_fails(self):
        log_count = frappe.db.count("Ostendo Sync Log")
        with patch.object(item_sync, "_fetch_items", side_effect=OstendoTimeoutError()):
            result = item_sync.preview_item_sync()
        self.assertEqual(result["status"], "Failed")
        self.assertFalse(result["database_modified"])
        self.assertIn("timeout", result["error"]["message"].lower())
        self.assertEqual(frappe.db.count("Ostendo Sync Log"), log_count)

    def test_sync_failure_is_logged_and_reported(self):
        with patch.object(item_sync, "_fetch_items", side_effect=OstendoTimeoutError()):
            result = item_sync.synchronize_items()
        self.assertEqual(result["status"], "Failed")
        self.assertTrue(result["sync_id"])
        log = frappe.get_doc("Ostendo Sync Log", result["sync_id"])
        self.assertEqual(log.status, "Failed")
        self.assertTrue(log.error_message)
        self.assertEqual(
            frappe.db.get_single_value("Ostendo Settings", "last_sync_status"), "Failed"
        )

    def test_guest_cannot_run_preview(self):
        frappe.set_user("Guest")
        try:
            with self.assertRaises(frappe.PermissionError):
                sync.preview_item_sync()
            with self.assertRaises(frappe.PermissionError):
                connection.test_connection()
        finally:
            frappe.set_user("Administrator")

    def test_administrator_can_sync(self):
        self.assertTrue(can_sync())

    def test_api_wrapper_returns_failed_dict_for_configuration_error(self):
        configure_settings(enabled=0)
        result = sync.preview_item_sync()
        self.assertEqual(result["status"], "Failed")
        self.assertFalse(result["database_modified"])
        self.assertIn("disabled", result["error"]["message"].lower())

    def test_sync_log_stores_no_api_key_on_failure(self):
        with patch.object(item_sync, "_fetch_items", side_effect=OstendoTimeoutError()):
            result = item_sync.synchronize_items()
        log = frappe.get_doc("Ostendo Sync Log", result["sync_id"])
        self.assertNotIn("LOCAL_TEST_KEY", (log.execution_details or "") + (log.error_message or ""))
