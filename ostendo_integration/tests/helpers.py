"""Shared test doubles and fixtures for the Ostendo integration tests."""

from __future__ import annotations

from typing import Any

import frappe
import requests

TEST_PREFIX = "OSTEST-"


class DummyResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        *,
        json_error: bool = False,
        text: str | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error
        self.text = text if text is not None else str(payload)
        self.headers: dict[str, str] = {}

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload


class DummySession:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self._responses:
            raise AssertionError("No dummy response left for this request")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def make_client(responses: list[Any], *, timeout: float = 5, configuration_id: int = 0):
    from ostendo_integration.services.ostendo_client import OstendoClient

    session = DummySession(responses)
    client = OstendoClient(
        base_url="http://ostendo-simulator:8100",
        api_key="LOCAL_TEST_KEY",
        configuration_id=configuration_id,
        timeout=timeout,
        items_endpoint="/api/items",
        session=session,
    )
    return client, session


def configure_settings(**overrides) -> Any:
    settings = frappe.get_single("Ostendo Settings")
    values = {
        "enabled": 1,
        "api_base_url": "http://ostendo-simulator:8100",
        "api_key": "LOCAL_TEST_KEY",
        "configuration_id": 0,
        "item_scope": "All Items",
        "request_timeout": 5,
        "items_endpoint": "/api/items",
        "default_item_group": "Products",
        "default_stock_uom": "Nos",
        "validate_barcode": 1,
        "sync_enabled": 0,
        "inactive_item_policy": "Skip",
        "sync_frequency": "Daily",
    }
    values.update(overrides)
    settings.set("category_filters", [])
    for key, value in values.items():
        settings.set(key, value)
    settings.flags.ignore_links = True
    settings.save(ignore_permissions=True)
    return settings


def cleanup_test_items() -> None:
    names = frappe.get_all(
        "Item", filters={"item_code": ["like", f"{TEST_PREFIX}%"]}, pluck="name"
    )
    for name in names:
        try:
            frappe.delete_doc("Item", name, force=1, ignore_permissions=True)
        except Exception:
            frappe.db.rollback()
    frappe.db.commit()


def cleanup_sync_logs() -> None:
    for name in frappe.get_all("Ostendo Sync Log", pluck="name"):
        try:
            frappe.delete_doc("Ostendo Sync Log", name, force=1, ignore_permissions=True)
        except Exception:
            frappe.db.rollback()
    frappe.db.commit()


def sample_items() -> list[dict]:
    return [
        {
            "ItemCode": f"{TEST_PREFIX}SER001",
            "Description": "Test Serai Powder",
            "BaseUnit": "KG",
            "Barcode": "9559990000015",
            "Active": True,
            "ItemType": "Raw Material",
        },
        {
            "ItemCode": f"{TEST_PREFIX}SAU001",
            "Description": "Test Serai Sauce",
            "BaseUnit": "BTL",
            "Barcode": "9559990000022",
            "Active": True,
            "ItemType": "Finished Good",
        },
    ]


def connection_errors():
    return requests.ConnectionError, requests.Timeout


def set_category_filters(categories: str | list[str]) -> list[str]:
    if isinstance(categories, str):
        categories = [value.strip() for value in categories.split(",") if value.strip()]
    settings = frappe.get_single("Ostendo Settings")
    settings.set("category_filters", [])
    for category in categories:
        settings.append("category_filters", {"category": category, "enabled": 1})
    settings.save(ignore_permissions=True)
    return [row.category for row in settings.category_filters]
