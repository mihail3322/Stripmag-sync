"""Low-level Ozon Seller API client built on httpx."""

import logging
from typing import Any

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

OZON_API_BASE = "https://api-seller.ozon.ru"


class OzonClient:
    """Thin async wrapper around Ozon Seller API."""

    def __init__(
        self,
        client_id: str | None = None,
        api_key: str | None = None,
    ):
        self.client_id = client_id or settings.ozon_client_id
        self.api_key = api_key or settings.ozon_api_key
        self._client: httpx.AsyncClient | None = None

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Client-Id": self.client_id,
            "Api-Key": self.api_key,
            "Content-Type": "application/json",
        }

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=OZON_API_BASE,
                headers=self.headers,
                timeout=60.0,
            )
        return self._client

    async def post(self, path: str, body: dict | None = None) -> dict:
        """POST to Ozon API and return parsed JSON."""
        client = await self._ensure_client()
        resp = await client.post(path, json=body or {})

        # Handle non-JSON responses (e.g. 404 text/plain)
        content_type = resp.headers.get("content-type", "")
        if "application/json" not in content_type:
            logger.error("Ozon API %s -> %d (non-JSON): %s", path, resp.status_code, resp.text[:200])
            raise OzonAPIError(resp.status_code, {"error": resp.text[:200]})

        data = resp.json()

        if resp.status_code >= 400:
            logger.error("Ozon API %s -> %d: %s", path, resp.status_code, data)
            raise OzonAPIError(resp.status_code, data)

        return data

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    # ---- High-level helpers ----

    async def get_category_tree(self, language: str = "RU") -> list[dict]:
        """POST /v1/description-category/tree"""
        data = await self.post(
            "/v1/description-category/tree",
            {"language": language},
        )
        return data.get("result", [])

    async def get_category_attributes(
        self, description_category_id: int, language: str = "RU", type_id: int = 0
    ) -> list[dict]:
        """POST /v1/description-category/attribute"""
        data = await self.post(
            "/v1/description-category/attribute",
            {
                "description_category_id": description_category_id,
                "language": language,
                "type_id": type_id,
            },
        )
        return data.get("result", [])

    async def get_attribute_values(
        self,
        description_category_id: int,
        attribute_id: int,
        type_id: int = 0,
        language: str = "RU",
        last_value_id: int = 0,
        limit: int = 5000,
    ) -> list[dict]:
        """POST /v1/description-category/attribute/values"""
        data = await self.post(
            "/v1/description-category/attribute/values",
            {
                "description_category_id": description_category_id,
                "attribute_id": attribute_id,
                "type_id": type_id,
                "language": language,
                "last_value_id": last_value_id,
                "limit": limit,
            },
        )
        return data.get("result", [])

    async def get_all_attribute_values(
        self,
        description_category_id: int,
        attribute_id: int,
        type_id: int = 0,
    ) -> list[str]:
        """Fetch ALL allowed values for an attribute with pagination.

        Returns a flat list of value strings.
        """
        all_values: list[str] = []
        last_value_id = 0
        while True:
            items = await self.get_attribute_values(
                description_category_id=description_category_id,
                attribute_id=attribute_id,
                type_id=type_id,
                last_value_id=last_value_id,
                limit=5000,
            )
            if not items:
                break
            for item in items:
                val = item.get("value", "")
                if val:
                    all_values.append(val)
                last_value_id = item.get("id", 0)
            if len(items) < 5000:
                break
        logger.info(
            "Loaded %d values for attr %d in category %d",
            len(all_values), attribute_id, description_category_id,
        )
        return all_values

    async def import_products(self, items: list[dict]) -> dict:
        """POST /v3/product/import — up to 100 items per call."""
        return await self.post("/v3/product/import", {"items": items})

    async def get_import_info(self, task_id: int) -> dict:
        """POST /v1/product/import/info"""
        return await self.post("/v1/product/import/info", {"task_id": task_id})

    async def update_prices(self, prices: list[dict]) -> dict:
        """POST /v1/product/import/prices"""
        return await self.post("/v1/product/import/prices", {"prices": prices})

    async def update_stocks(self, stocks: list[dict]) -> dict:
        """POST /v2/products/stocks"""
        return await self.post("/v2/products/stocks", {"stocks": stocks})

    async def get_product_list(
        self,
        offer_ids: list[str] | None = None,
        last_id: str = "",
        limit: int = 100,
        visibility: str = "ALL",
    ) -> dict:
        """POST /v3/product/list"""
        body: dict[str, Any] = {
            "filter": {"visibility": visibility},
            "limit": limit,
        }
        if offer_ids:
            body["filter"]["offer_id"] = offer_ids
        if last_id:
            body["last_id"] = last_id
        return await self.post("/v3/product/list", body)

    async def get_product_info(self, offer_id: str) -> dict:
        """POST /v2/product/info"""
        return await self.post("/v2/product/info", {"offer_id": offer_id})

    async def get_product_info_list(self, product_ids: list[int]) -> list[dict]:
        """POST /v2/product/info/list — batch info (up to 1000 ids)."""
        data = await self.post(
            "/v2/product/info/list",
            {"product_id": product_ids},
        )
        return data.get("result", {}).get("items", [])

    async def get_all_products(self, limit_total: int | None = None) -> list[dict]:
        """Fetch ALL products from Ozon account with pagination.

        1) /v2/product/list to collect all product_ids
        2) /v2/product/info/list to get details in batches of 1000
        """
        # Step 1: collect all product IDs
        all_ids: list[int] = []
        last_id = ""
        while True:
            data = await self.get_product_list(last_id=last_id, limit=1000)
            result = data.get("result", {})
            items = result.get("items", [])
            for item in items:
                all_ids.append(item["product_id"])
            last_id = result.get("last_id", "")
            total = result.get("total", 0)
            logger.info("Fetched product IDs: %d / %d", len(all_ids), total)
            if not items or not last_id:
                break
            if limit_total and len(all_ids) >= limit_total:
                all_ids = all_ids[:limit_total]
                break

        if not all_ids:
            return []

        # Step 2: fetch details in batches of 1000
        all_products: list[dict] = []
        for i in range(0, len(all_ids), 1000):
            batch = all_ids[i : i + 1000]
            items = await self.get_product_info_list(batch)
            all_products.extend(items)
            logger.info("Fetched product details: %d / %d", len(all_products), len(all_ids))

        return all_products


class OzonAPIError(Exception):
    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Ozon API error {status_code}: {detail}")
