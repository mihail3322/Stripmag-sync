"""Transform local Product into Ozon import payload using category mappings."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.category_mapping import CategoryMapping
from ..models.product import Product

logger = logging.getLogger(__name__)


async def build_ozon_payload(
    product: Product,
    db: AsyncSession,
) -> dict | None:
    """Build a single /v3/product/import item from a Product + its category mapping.

    Returns None if the product's category is not yet mapped.
    """
    if not product.name:
        return None

    # Find category mapping
    mapping = None
    if product.category_id:
        mapping = (
            await db.execute(
                select(CategoryMapping).where(
                    CategoryMapping.stripmag_category_id == product.category_id
                )
            )
        ).scalar_one_or_none()

    offer_id = f"SM-{product.stripmag_id}"

    # Images: Ozon expects a flat list of URL strings
    images = []
    if product.images:
        images = [url for url in product.images if isinstance(url, str) and url.startswith("http")]

    # Base attributes
    attrs = []

    # Brand (Ozon attr id=85)
    if product.brand:
        attrs.append({
            "complex_id": 0,
            "id": 85,
            "values": [{"value": product.brand}],
        })

    # Name (Ozon attr id=4180)
    attrs.append({
        "complex_id": 0,
        "id": 4180,
        "values": [{"value": product.name[:500]}],
    })

    # Apply attribute mapping from CategoryMapping if available
    if mapping and mapping.attribute_mapping:
        attr_map = mapping.attribute_mapping
        product_attrs = product.attributes or {}

        for sm_key, ozon_attr_id in attr_map.items():
            value = product_attrs.get(sm_key)
            if value:
                attrs.append({
                    "complex_id": 0,
                    "id": int(ozon_attr_id),
                    "values": [{"value": str(value)}],
                })

    payload: dict = {
        "offer_id": offer_id,
        "name": product.name[:500],
        "price": str(float(product.price)) if product.price else "0",
        "old_price": str(float(product.old_price)) if product.old_price else "0",
        "currency_code": product.currency or "RUB",
        "vat": "0",
        "description": (product.description or "")[:6000],
        "images": images,
        "attributes": attrs,
    }

    # Set Ozon description_category_id from mapping
    if mapping:
        payload["description_category_id"] = mapping.ozon_category_id

    # Dimensions & weight
    if product.barcode:
        payload["barcode"] = product.barcode
    if product.weight:
        payload["weight"] = product.weight
        payload["weight_unit"] = "g"
    if product.dimensions:
        payload["dimension_unit"] = "mm"
        payload["depth"] = product.dimensions.get("length", 0)
        payload["width"] = product.dimensions.get("width", 0)
        payload["height"] = product.dimensions.get("height", 0)

    return payload
