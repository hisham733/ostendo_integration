from __future__ import annotations

import requests
from frappe.tests.utils import FrappeTestCase

from ostendo_integration.services.ostendo_client import (
    OstendoAuthenticationError,
    OstendoConnectionError,
    OstendoHTTPError,
    OstendoResponseError,
    OstendoTimeoutError,
)
from ostendo_integration.tests.helpers import DummyResponse, make_client

HEALTH = {"status": "running", "service": "Ostendo API Simulator", "version": "1.0.0"}


def items_page(codes, total=None, offset=0):
    return {
        "meta": {
            "configuration_id": 0,
            "total": total if total is not None else len(codes),
            "limit": 100,
            "offset": offset,
            "returned": len(codes),
        },
        "data": [{"ItemCode": code, "Description": code} for code in codes],
    }


class TestOstendoClientConnection(FrappeTestCase):
    def test_successful_connection_and_no_key_leak(self):
        client, session = make_client(
            [
                DummyResponse(payload=HEALTH),
                DummyResponse(payload=items_page(["SER001"], total=36)),
            ]
        )
        result = client.test_connection()
        self.assertTrue(result["connected"])
        self.assertEqual(result["service"], "Ostendo API Simulator")
        self.assertEqual(result["items_visible"], 36)
        self.assertEqual(result["sample_item"], "SER001")
        for call in session.calls:
            self.assertNotIn("LOCAL_TEST_KEY", call["url"])
            self.assertNotIn("apikey", call.get("params", {}))
            self.assertEqual(call["headers"]["X-API-Key"], "LOCAL_TEST_KEY")

    def test_invalid_api_key_raises_authentication_error(self):
        client, _ = make_client(
            [
                DummyResponse(
                    status_code=401,
                    payload={"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}},
                )
            ]
        )
        with self.assertRaises(OstendoAuthenticationError) as ctx:
            client.test_connection()
        self.assertNotIn("LOCAL_TEST_KEY", str(ctx.exception))

    def test_connection_failure_raises_connection_error(self):
        client, _ = make_client([requests.ConnectionError("refused")])
        with self.assertRaises(OstendoConnectionError):
            client.test_connection()

    def test_timeout_raises_timeout_error(self):
        client, _ = make_client([requests.Timeout("slow")])
        with self.assertRaises(OstendoTimeoutError):
            client.test_connection()

    def test_http_500_raises_http_error(self):
        client, _ = make_client(
            [DummyResponse(status_code=500, payload={"error": {"code": "SIMULATED_SERVER_ERROR", "message": "boom"}})]
        )
        with self.assertRaises(OstendoHTTPError) as ctx:
            client.test_connection()
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.code, "SIMULATED_SERVER_ERROR")

    def test_http_error_with_non_dict_detail_does_not_crash(self):
        client, _ = make_client([DummyResponse(status_code=500, payload={"detail": "upstream boom"})])
        with self.assertRaises(OstendoHTTPError) as ctx:
            client.test_connection()
        self.assertIsNone(ctx.exception.code)

    def test_invalid_json_raises_response_error(self):
        client, _ = make_client([DummyResponse(payload=None, json_error=True)])
        with self.assertRaises(OstendoResponseError):
            client.test_connection()

    def test_unexpected_payload_shape_raises_response_error(self):
        client, _ = make_client([DummyResponse(payload={"unexpected": True})])
        with self.assertRaises(OstendoResponseError):
            client.test_connection()

    def test_pagination_collects_all_pages(self):
        client, session = make_client(
            [
                DummyResponse(payload=items_page(["A", "B"], total=3, offset=0)),
                DummyResponse(payload=items_page(["C"], total=3, offset=2)),
            ]
        )
        items = client.get_all_items(page_size=2)
        self.assertEqual([row["ItemCode"] for row in items], ["A", "B", "C"])
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[1]["params"]["offset"], 2)

    def test_get_item_returns_none_on_404(self):
        client, _ = make_client(
            [DummyResponse(status_code=404, payload={"error": {"code": "ITEM_NOT_FOUND", "message": "nope"}})]
        )
        self.assertIsNone(client.get_item("UNKNOWN"))

    def test_get_categories(self):
        client, session = make_client(
            [DummyResponse(payload={"configuration_id": 3, "total": 2, "categories": ["RM-D", "Basket"]})]
        )
        self.assertEqual(client.get_categories(), ["Basket", "RM-D"])
        self.assertEqual(session.calls[0]["params"], {"configuration": 0})

    def test_get_all_items_forwards_modified_since_and_category(self):
        client, session = make_client(
            [DummyResponse(payload=items_page(["A"], total=1))]
        )
        client.get_all_items(
            filters={"modified_since": "2026-01-02 03:04:05", "category": ["RM-D", "Basket"]}
        )
        params = session.calls[0]["params"]
        self.assertEqual(params["modified_since"], "2026-01-02 03:04:05")
        self.assertEqual(params["category"], ["RM-D", "Basket"])
