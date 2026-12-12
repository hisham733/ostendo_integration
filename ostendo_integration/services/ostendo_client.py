"""HTTP client for the Ostendo simulator.

This module knows nothing about ERPNext documents. It builds URLs, authenticates,
enforces timeouts, validates response structure and raises typed exceptions.
API keys travel only in the ``X-API-Key`` header, never in URLs or log lines.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote, urlparse

import requests

logger = logging.getLogger(__name__)

_KEY_RE = re.compile(r"(?i)(apikey|api_key)=([^&\s]+)")
_SENSITIVE_RE = re.compile(r"(?i)(authorization|x-api-key)\s*[:=]\s*\S+")


def sanitize_text(value: str, limit: int = 300) -> str:
    value = _KEY_RE.sub(r"\1=[REDACTED]", value or "")
    value = _SENSITIVE_RE.sub(r"\1=[REDACTED]", value)
    value = value.replace("\n", " ").strip()
    return value[:limit]


class OstendoError(Exception):
    """Base class for all integration errors with a safe public message."""

    default_message = "Ostendo integration error."

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        self.public_message = sanitize_text(message or self.default_message)
        self.code = code
        super().__init__(self.public_message)

    def as_dict(self) -> dict[str, Any]:
        return {"error": self.__class__.__name__, "message": self.public_message, "code": self.code}


class OstendoConfigurationError(OstendoError):
    default_message = "Ostendo connection is not configured correctly."


class OstendoAuthenticationError(OstendoError):
    default_message = "Ostendo rejected the API key."


class OstendoNotFoundError(OstendoError):
    default_message = "Ostendo resource was not found."


class OstendoHTTPError(OstendoError):
    default_message = "Ostendo returned an HTTP error."

    def __init__(self, status_code: int, message: str | None = None, *, code: str | None = None):
        self.status_code = status_code
        super().__init__(message, code=code)


class OstendoResponseError(OstendoError):
    default_message = "Ostendo returned a response that could not be understood."


class OstendoTimeoutError(OstendoError):
    default_message = "Ostendo did not respond before the timeout."


class OstendoConnectionError(OstendoError):
    default_message = "Could not connect to Ostendo."


class OstendoClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        configuration_id: int = 0,
        timeout: float = 10,
        items_endpoint: str = "/api/items",
        categories_endpoint: str = "/api/categories",
        session: requests.Session | None = None,
    ) -> None:
        base_url = (base_url or "").strip().rstrip("/")
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise OstendoConfigurationError("API base URL must be a valid http(s) URL.")
        if parsed.username or parsed.password:
            raise OstendoConfigurationError("API base URL must not embed credentials.")
        if not api_key:
            raise OstendoConfigurationError("An API key is required.")
        if not isinstance(configuration_id, int) or configuration_id < 0:
            raise OstendoConfigurationError("Configuration id must be a non-negative integer.")
        if not timeout or timeout <= 0:
            raise OstendoConfigurationError("Timeout must be greater than zero.")

        self.base_url = base_url
        self._api_key = api_key
        self.configuration_id = configuration_id
        self.timeout = float(timeout)
        self.items_endpoint = items_endpoint if items_endpoint.startswith("/") else "/" + items_endpoint
        self.categories_endpoint = (
            categories_endpoint if categories_endpoint.startswith("/") else "/" + categories_endpoint
        )
        self.session = session or requests.Session()

    def _url(self, path: str) -> str:
        return self.base_url + path

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "X-API-Key": self._api_key}

    def _request(self, path: str, params: dict | None = None) -> Any:
        url = self._url(path)
        try:
            response = self.session.request(
                "GET",
                url,
                headers=self._headers(),
                params=params or {},
                timeout=self.timeout,
                verify=True,
            )
        except requests.Timeout as exc:
            raise OstendoTimeoutError() from exc
        except requests.ConnectionError as exc:
            raise OstendoConnectionError() from exc
        except requests.RequestException as exc:
            raise OstendoError("The HTTP request failed.") from exc

        if response.status_code == 401:
            raise OstendoAuthenticationError(self._error_message(response))
        if response.status_code == 404:
            raise OstendoNotFoundError(self._error_message(response))
        if response.status_code >= 400:
            raise OstendoHTTPError(
                response.status_code,
                self._error_message(response),
                code=self._error_code(response),
            )

        try:
            return response.json()
        except ValueError as exc:
            raise OstendoResponseError("Response body is not valid JSON.") from exc

    @staticmethod
    def _error_code(response: requests.Response) -> str | None:
        try:
            body = response.json()
        except ValueError:
            return None
        if not isinstance(body, dict):
            return None
        error = body.get("error")
        if isinstance(error, dict):
            return error.get("code")
        detail = body.get("detail")
        if isinstance(detail, dict):
            detail_error = detail.get("error")
            if isinstance(detail_error, dict):
                return detail_error.get("code")
        return None

    @staticmethod
    def _error_message(response: requests.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return sanitize_text(f"HTTP {response.status_code}: {response.text}")
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict) and error.get("message"):
                return sanitize_text(str(error["message"]))
            if isinstance(body.get("detail"), dict):
                detail = body["detail"]
                if isinstance(detail.get("error"), dict) and detail["error"].get("message"):
                    return sanitize_text(str(detail["error"]["message"]))
        return sanitize_text(f"HTTP {response.status_code} from Ostendo.")

    @staticmethod
    def _extract_items(payload: Any) -> tuple[list[dict], int]:
        if isinstance(payload, list):
            rows = payload
            return rows, len(rows)
        if not isinstance(payload, dict):
            raise OstendoResponseError("Expected an object or array of items.")
        if isinstance(payload.get("data"), list):
            meta = payload.get("meta") or {}
            total = meta.get("total", len(payload["data"]))
            return payload["data"], int(total)
        if isinstance(payload.get("Rows"), list):
            return payload["Rows"], int(payload.get("TotalRows", len(payload["Rows"])))
        raise OstendoResponseError("Response does not contain an item list.")

    def test_connection(self) -> dict[str, Any]:
        health = self._request("/health")
        if not isinstance(health, dict) or health.get("status") != "running":
            raise OstendoResponseError("Health endpoint did not report a running service.")
        payload = self._request(
            self.items_endpoint,
            {"configuration": self.configuration_id, "limit": 1, "offset": 0},
        )
        items, total = self._extract_items(payload)
        return {
            "connected": True,
            "service": health.get("service"),
            "version": health.get("version"),
            "configuration_id": self.configuration_id,
            "items_visible": total,
            "sample_item": items[0].get("ItemCode") if items else None,
        }

    def get_items(
        self,
        filters: dict | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "configuration": self.configuration_id,
            "limit": limit,
            "offset": offset,
        }
        for key in ("item_code", "search", "active", "modified_since", "category"):
            if filters and filters.get(key) is not None:
                params[key] = filters[key]
        payload = self._request(self.items_endpoint, params)
        items, total = self._extract_items(payload)
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def get_item(self, item_code: str) -> dict | None:
        try:
            payload = self._request(
                f"{self.items_endpoint}/{quote(str(item_code), safe='')}",
                {"configuration": self.configuration_id},
            )
        except OstendoNotFoundError:
            return None
        if not isinstance(payload, dict):
            raise OstendoResponseError("Single item response must be an object.")
        return payload

    def get_categories(self) -> list[str]:
        payload = self._request(
            self.categories_endpoint,
            {"configuration": self.configuration_id},
        )
        if isinstance(payload, dict):
            rows = payload.get("categories")
            if rows is None:
                rows = payload.get("data")
        else:
            rows = payload
        if not isinstance(rows, list):
            raise OstendoResponseError("Response does not contain a category list.")
        categories: set[str] = set()
        for row in rows:
            value = row.get("Category") if isinstance(row, dict) else row
            text = str(value or "").strip()
            if text:
                categories.add(text)
        categories.discard("")
        return sorted(categories, key=str.lower)

    def get_all_items(
        self,
        page_size: int = 100,
        max_pages: int = 200,
        filters: dict | None = None,
    ) -> list[dict]:
        collected: dict[str, dict] = {}
        offset = 0
        pages = 0
        while pages < max_pages:
            page = self.get_items(filters=filters, limit=page_size, offset=offset)
            rows = page["items"]
            for row in rows:
                if not isinstance(row, dict):
                    raise OstendoResponseError("Item list contains a non-object entry.")
                code = str(row.get("ItemCode") or "").strip()
                key = code or f"__row_{offset}_{len(collected)}"
                collected.setdefault(key, row)

            pages += 1
            offset += len(rows)
            total = page["total"]
            if not rows or len(rows) < page_size or offset >= total:
                break
        return list(collected.values())
