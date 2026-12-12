from __future__ import annotations

import frappe
from frappe.tests.utils import FrappeTestCase

from ostendo_integration.services.item_mapper import (
    DEFAULT_MAPPINGS,
    map_item,
    validate_mapping_targets,
)
from ostendo_integration.services.item_validator import is_non_stock, validate_mapped_item
from ostendo_integration.services.ostendo_client import OstendoConfigurationError
from ostendo_integration.tests.helpers import configure_settings


class TestItemMapping(FrappeTestCase):
    def setUp(self):
        self.settings = configure_settings()

    def test_default_mapping_produces_erpnext_fields(self):
        mapped, errors = map_item(
            {
                "ItemCode": "SER001",
                "Description": "Serai Powder",
                "BaseUnit": "KG",
                "Barcode": "955100000001",
                "Active": True,
                "ItemType": "Raw Material",
            },
            DEFAULT_MAPPINGS,
        )
        self.assertEqual(errors, [])
        self.assertEqual(mapped["item_code"], "SER001")
        self.assertEqual(mapped["item_name"], "Serai Powder")
        self.assertEqual(mapped["stock_uom"], "KG")
        self.assertFalse(mapped["disabled"])
        self.assertEqual(mapped["custom_ostendo_item_type"], "Raw Material")
        self.assertEqual(
            mapped["barcodes"], [{"barcode": "955100000001", "barcode_type": "EAN"}]
        )

    def test_invert_boolean_turns_inactive_into_disabled(self):
        mapped, errors = map_item({"ItemCode": "X", "Active": False}, DEFAULT_MAPPINGS)
        self.assertEqual(errors, [])
        self.assertIs(mapped["disabled"], True)

    def test_missing_required_item_code_is_reported(self):
        mapped, errors = map_item({"Description": "No code"}, DEFAULT_MAPPINGS)
        self.assertTrue(any("ItemCode" in error for error in errors))
        self.assertNotIn("erpnext_field", mapped)

    def test_real_export_headers_map_through_aliases(self):
        mapped, errors = map_item(
            {
                "Item Code": "CB001",
                "Description": "Hilo Kaya Box",
                "Unit": "Pcs",
                "Status": "Active",
                "Category": "Carton Box",
                "Barcode": "",
            },
            DEFAULT_MAPPINGS,
        )
        self.assertEqual(errors, [])
        self.assertEqual(mapped["item_code"], "CB001")
        self.assertEqual(mapped["stock_uom"], "Pcs")
        self.assertIs(mapped["disabled"], False)
        self.assertEqual(mapped["custom_ostendo_item_type"], "Carton Box")
        self.assertNotIn("barcodes", mapped)

    def test_status_inactive_maps_to_disabled(self):
        mapped, errors = map_item(
            {"Item Code": "CB002", "Description": "Old box", "Status": "Inactive"},
            DEFAULT_MAPPINGS,
        )
        self.assertEqual(errors, [])
        self.assertIs(mapped["disabled"], True)

    def test_barcode_absent_becomes_empty_list(self):
        mapped, errors = map_item(
            {"ItemCode": "X", "Description": "No barcode", "BaseUnit": "KG", "Active": True},
            DEFAULT_MAPPINGS,
        )
        self.assertEqual(errors, [])
        self.assertNotIn("barcodes", mapped)

    def test_custom_field_exists_on_item(self):
        self.assertTrue(frappe.get_meta("Item").has_field("custom_ostendo_item_type"))

    def test_mapping_targets_are_valid(self):
        validate_mapping_targets(DEFAULT_MAPPINGS)

    def test_unknown_destination_field_is_rejected(self):
        with self.assertRaises(OstendoConfigurationError):
            validate_mapping_targets(
                [
                    {"ostendo_field": "ItemCode", "erpnext_field": "item_code", "enabled": True},
                    {"ostendo_field": "Foo", "erpnext_field": "does_not_exist", "enabled": True},
                ]
            )

    def test_missing_item_code_mapping_is_rejected(self):
        with self.assertRaises(OstendoConfigurationError):
            validate_mapping_targets(
                [{"ostendo_field": "Description", "erpnext_field": "item_name", "enabled": True}]
            )

    def test_validator_falls_back_to_item_code_name_and_validates_uom(self):
        mapped, errors = validate_mapped_item(
            {"item_code": "X", "stock_uom": "NOT_A_UOM"}, self.settings
        )
        self.assertEqual(mapped["item_name"], "X")
        self.assertTrue(any("NOT_A_UOM" in error for error in errors))

    def test_validator_rejects_invalid_barcode(self):
        mapped, errors = validate_mapped_item(
            {
                "item_code": "X",
                "item_name": "X",
                "stock_uom": "KG",
                "barcodes": [{"barcode": "ABC"}],
            },
            self.settings,
        )
        self.assertTrue(any("8-14 digits" in error for error in errors))

    def test_non_stock_detection(self):
        self.assertTrue(is_non_stock({"custom_ostendo_item_type": "Non-Stock"}))
        self.assertFalse(is_non_stock({"custom_ostendo_item_type": "Raw Material"}))
