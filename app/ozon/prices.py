"""Ozon price sync — update prices for existing products."""

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.ozon_product import OzonProduct
from ..models.product import Product
from .client import OzonClient, OzonAPIError

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


async def sync_prices(db: AsyncSession) -> dict:
    """Push current prices from local DB to Ozon for all active OzonProducts."""
    stats = {"total": 0, "succeeded": 0, "failed": 0}

    # Get all active Ozon products with their local product data
    rows = (
        await db.execute(
            select(OzonProduct, Product)
            .join(Product, OzonProduct.product_id == Product.id)
            .where(OzonProduct.status.in_(["active", "pending", "moderation"]))
            .where(Product.is_active == True)
        )
    ).all()

    stats["total"] = len(rows)
    if not rows:
        return stats

    client = OzonClient()
    try:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i : i + BATCH_SIZE]
            prices = []

            for ozon_prod, product in batch:
                price_entry = {
                    "offer_id": ozon_prod.offer_id,
                    "price": str(float(product.price)) if product.price else "0",
                    "old_price": str(float(product.old_price)) if product.old_price else "0",
                    "currency_code": product.currency or "RUB",
                }
                if ozon_prod.ozon_product_id:
                    price_entry["product_id"] = ozon_prod.ozon_product_id

                prices.append(price_entry)

            try:
                await client.update_prices(prices)
                stats["succeeded"] += len(prices)

                for ozon_prod, _ in batch:
                    ozon_prod.last_sync_at = datetime.utcnow()

            except OzonAPIError as e:
                logger.error("Price sync batch failed: %s", e)
                stats["failed"] += len(prices)

        await db.commit()
    finally:
        await client.close()

    return stats
