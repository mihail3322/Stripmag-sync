"""Ozon product importer — batch upload via /v3/product/import."""

import logging
from datetime import datetime
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.ozon_product import OzonProduct
from ..models.product import Product
from .client import OzonClient, OzonAPIError

logger = logging.getLogger(__name__)

BATCH_SIZE = 100

# Fallback Ozon category for adult products when no mapping exists
# "Товары для взрослых > Секс игрушки > Вибратор"
DEFAULT_OZON_DESC_CATEGORY_ID = 17028959
DEFAULT_OZON_TYPE_ID = 96513  # Вибратор (generic fallback)

# Ozon attribute IDs that require dictionary values
ATTR_MATERIAL = 4541
ATTR_COLOR = 10096

FUZZY_THRESHOLD = 0.55  # minimum similarity to accept a match

# Manual overrides for values that fuzzy matching gets wrong
MANUAL_OVERRIDES: dict[int, dict[str, str]] = {
    ATTR_COLOR: {
        "телесный": "бежевый",
        "flesh": "бежевый",
    },
    ATTR_MATERIAL: {
        "кибер-кожа": "Искусственная кожа",
        "киберкожа": "Искусственная кожа",
        "cyberskin": "CyberSkin",
        "tpe": "Термопластичный эластомер",
    },
}


# ---------------------------------------------------------------------------
# Fuzzy-matching helpers
# ---------------------------------------------------------------------------

class OzonValueMatcher:
    """Caches Ozon dictionary values and fuzzy-matches incoming strings."""

    def __init__(self):
        self._dicts: dict[int, list[str]] = {}  # attr_id -> [allowed values]
        self._cache: dict[tuple[int, str], str | None] = {}  # (attr_id, raw) -> matched

    async def load(self, client: OzonClient, attr_ids: list[int]) -> None:
        """Pre-load allowed values for given attribute IDs."""
        for attr_id in attr_ids:
            if attr_id in self._dicts:
                continue
            try:
                values = await client.get_all_attribute_values(
                    description_category_id=DEFAULT_OZON_DESC_CATEGORY_ID,
                    attribute_id=attr_id,
                    type_id=DEFAULT_OZON_TYPE_ID,
                )
                self._dicts[attr_id] = values
            except Exception:
                logger.warning("Failed to load values for attr %d", attr_id, exc_info=True)
                self._dicts[attr_id] = []

    def match(self, attr_id: int, raw_value: str) -> str | None:
        """Return the closest Ozon dictionary value, or None if no good match."""
        key = (attr_id, raw_value)
        if key in self._cache:
            return self._cache[key]

        allowed = self._dicts.get(attr_id, [])
        if not allowed:
            self._cache[key] = None
            return None

        raw_lower = raw_value.lower().strip()

        # 0. Check manual overrides first
        overrides = MANUAL_OVERRIDES.get(attr_id, {})
        override_val = overrides.get(raw_lower)
        if override_val:
            # Verify override value exists in dictionary
            for val in allowed:
                if val.lower() == override_val.lower():
                    self._cache[key] = val
                    return val
            # Use override as-is if not in dictionary (Ozon may still accept)
            self._cache[key] = override_val
            return override_val

        # 1. Try exact match (case-insensitive)
        for val in allowed:
            if val.lower() == raw_lower:
                self._cache[key] = val
                return val

        # 2. Try substring match: raw value contains allowed or vice versa
        for val in allowed:
            vl = val.lower()
            if vl in raw_lower or raw_lower in vl:
                self._cache[key] = val
                return val

        # 3. Try matching individual words from raw (e.g. "поливинилхлорид (ПВХ, PVC)" -> "ПВХ")
        raw_parts = [p.strip("(),. ") for p in raw_value.replace(",", " ").split()]
        for part in raw_parts:
            if len(part) < 2:
                continue
            part_lower = part.lower()
            for val in allowed:
                if val.lower() == part_lower:
                    self._cache[key] = val
                    return val

        # 4. Fuzzy match
        best_val = None
        best_score = 0.0
        for val in allowed:
            score = SequenceMatcher(None, raw_lower, val.lower()).ratio()
            if score > best_score:
                best_score = score
                best_val = val

        if best_score >= FUZZY_THRESHOLD and best_val:
            logger.debug("Fuzzy match attr %d: '%s' -> '%s' (%.2f)", attr_id, raw_value, best_val, best_score)
            self._cache[key] = best_val
            return best_val

        logger.debug("No match for attr %d: '%s' (best=%.2f)", attr_id, raw_value, best_score)
        self._cache[key] = None
        return None


# ---------------------------------------------------------------------------
# Upload orchestrator
# ---------------------------------------------------------------------------

async def upload_products(
    db: AsyncSession,
    product_ids: list[int] | None = None,
) -> dict:
    """Upload products to Ozon in batches of 100.

    If product_ids is None, uploads all products that have no OzonProduct record yet.
    Returns stats dict.
    """
    stats = {"total": 0, "succeeded": 0, "failed": 0, "errors": []}

    # Find products to upload
    if product_ids:
        products = (
            await db.execute(select(Product).where(Product.id.in_(product_ids)))
        ).scalars().all()
    else:
        subq = select(OzonProduct.product_id)
        products = (
            await db.execute(
                select(Product).where(Product.id.notin_(subq), Product.is_active == True)  # noqa: E712
            )
        ).scalars().all()

    stats["total"] = len(products)
    if not products:
        return stats

    client = OzonClient()
    try:
        # Pre-load Ozon dictionaries for Material and Color
        matcher = OzonValueMatcher()
        await matcher.load(client, [ATTR_MATERIAL, ATTR_COLOR])

        # Process in batches
        for i in range(0, len(products), BATCH_SIZE):
            batch = products[i : i + BATCH_SIZE]
            items = []
            product_map = {}

            for p in batch:
                payload = _build_import_payload(p, matcher)
                if payload:
                    items.append(payload)
                    product_map[payload["offer_id"]] = p

            if not items:
                continue

            try:
                result = await client.import_products(items)
                task_id = result.get("result", {}).get("task_id")
                logger.info(
                    "Ozon import batch %d-%d: task_id=%s",
                    i, i + len(batch), task_id,
                )

                for offer_id, product in product_map.items():
                    ozon_prod = OzonProduct(
                        product_id=product.id,
                        offer_id=offer_id,
                        status="pending",
                        last_sync_at=datetime.utcnow(),
                    )
                    db.add(ozon_prod)
                    stats["succeeded"] += 1

            except OzonAPIError as e:
                logger.error("Ozon import batch failed: %s", e)
                stats["failed"] += len(items)
                stats["errors"].append(str(e))

                for product in product_map.values():
                    ozon_prod = OzonProduct(
                        product_id=product.id,
                        offer_id=f"SM-{product.stripmag_id}",
                        status="failed",
                        last_error=str(e),
                        last_sync_at=datetime.utcnow(),
                    )
                    db.add(ozon_prod)

        await db.commit()
    finally:
        await client.close()

    return stats


# ---------------------------------------------------------------------------
# Payload builder
# ---------------------------------------------------------------------------

def _build_import_payload(product: Product, matcher: OzonValueMatcher) -> dict | None:
    """Convert a local Product into the Ozon /v3/product/import item format."""
    if not product.name:
        return None

    offer_id = f"SM-{product.stripmag_id}"

    # Images: Ozon expects a flat list of URL strings
    images = []
    if product.images:
        images = [url for url in product.images if isinstance(url, str) and url.startswith("http")]

    model_name = product.vendor_code or product.name[:100]

    attrs = []

    # id=85 — Бренд (REQUIRED)
    brand = product.brand or "Noname"
    attrs.append({"complex_id": 0, "id": 85, "values": [{"value": brand}]})

    # id=9048 — Название модели (REQUIRED)
    attrs.append({"complex_id": 0, "id": 9048, "values": [{"value": model_name}]})

    # id=8229 — Тип (REQUIRED)
    type_name = "Секс-игрушка"
    if product.category_name:
        parts = product.category_name.split(" > ")
        type_name = parts[-1] if len(parts) > 1 else parts[0]
    attrs.append({"complex_id": 0, "id": 8229, "values": [{"value": type_name}]})

    # id=4180 — Название
    attrs.append({"complex_id": 0, "id": 4180, "values": [{"value": product.name[:500]}]})

    # id=4497 — Вес с упаковкой, г
    weight_g = product.weight or 200
    attrs.append({"complex_id": 0, "id": 4497, "values": [{"value": str(weight_g)}]})

    # id=4383 — Вес товара, г
    attrs.append({"complex_id": 0, "id": 4383, "values": [{"value": str(weight_g)}]})

    # id=4566 — Длина, см
    length_cm = 10
    if product.dimensions and product.dimensions.get("length_cm"):
        length_cm = product.dimensions["length_cm"]
    attrs.append({"complex_id": 0, "id": 4566, "values": [{"value": str(length_cm)}]})

    # id=4568 — Ширина/диаметр, мм
    diameter_mm = 30
    if product.dimensions and product.dimensions.get("diameter_cm"):
        diameter_mm = int(product.dimensions["diameter_cm"] * 10)
    attrs.append({"complex_id": 0, "id": 4568, "values": [{"value": str(diameter_mm)}]})

    # id=4541 — Материал (dictionary value via fuzzy match)
    product_attrs = product.attributes or {}
    material_raw = product_attrs.get("Материал")
    if material_raw:
        matched = matcher.match(ATTR_MATERIAL, material_raw)
        if matched:
            attrs.append({"complex_id": 0, "id": ATTR_MATERIAL, "values": [{"value": matched}]})

    # id=10096 — Цвет товара (dictionary value via fuzzy match)
    colors = product_attrs.get("Цвета")
    if colors and isinstance(colors, list) and colors:
        matched = matcher.match(ATTR_COLOR, colors[0])
        if matched:
            attrs.append({"complex_id": 0, "id": ATTR_COLOR, "values": [{"value": matched}]})

    payload = {
        "offer_id": offer_id,
        "name": product.name[:500],
        "description_category_id": DEFAULT_OZON_DESC_CATEGORY_ID,
        "type_id": DEFAULT_OZON_TYPE_ID,
        "price": str(float(product.price)) if product.price else "0",
        "old_price": str(float(product.old_price)) if product.old_price else "0",
        "currency_code": product.currency or "RUB",
        "vat": "0",
        "description": (product.description or "")[:6000],
        "images": images,
        "attributes": attrs,
        "weight": weight_g,
        "weight_unit": "g",
        "dimension_unit": "mm",
        "depth": int(length_cm * 10),
        "width": diameter_mm,
        "height": diameter_mm,
    }

    if product.barcode:
        payload["barcode"] = product.barcode

    return payload
